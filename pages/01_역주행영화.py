
import streamlit as st
import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

import time
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo


# =========================================================
# 1. 기본 설정
# =========================================================

st.set_page_config(
    page_title="역주행 영화 분석",
    page_icon="🎬",
    layout="wide"
)

KST = ZoneInfo("Asia/Seoul")

API_URL = (
    "https://www.kobis.or.kr/kobisopenapi/"
    "webservice/rest/boxoffice/"
    "searchWeeklyBoxOfficeList.json"
)

REQUEST_INTERVAL = 0.2
ESTIMATED_SECONDS_PER_REQUEST = 2.0
MAX_RETRIES = 2

st.title("역주행 영화 분석")
st.caption(
    "KOBIS 주간 박스오피스 데이터를 활용한 "
    "개봉 초반 대비 이후 관객 수 증가 분석"
)


# =========================================================
# 2. API 키 확인
# =========================================================

try:
    API_KEY = st.secrets["KOBIS_KEY"]

except Exception:
    st.error(
        "KOBIS_KEY를 찾을 수 없습니다.\n\n"
        "Streamlit Cloud의 Settings → Secrets에서 "
        "KOBIS_KEY를 설정해 주세요."
    )
    st.stop()


# =========================================================
# 3. 날짜 및 숫자 변환 함수
# =========================================================

def parse_date(value):

    if value is None:
        return None

    value = str(value).strip()

    if not value:
        return None

    for fmt in ("%Y%m%d", "%Y-%m-%d"):

        try:
            return datetime.strptime(value, fmt).date()

        except ValueError:
            continue

    return None


def convert_number(value):

    if value is None or value == "":
        return None

    try:

        number = int(float(str(value).replace(",", "")))

        if number < 0:
            return None

        return number

    except (ValueError, TypeError):
        return None


def parse_show_range(value):

    if not value:
        return None, None

    parts = str(value).split("~")

    if len(parts) != 2:
        return None, None

    return (
        parse_date(parts[0].strip()),
        parse_date(parts[1].strip())
    )


def format_date(value):

    if value is None or pd.isna(value):
        return "-"

    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")

    return str(value)


def format_number(value):

    if value is None or pd.isna(value):
        return "-"

    return f"{int(value):,}"


# =========================================================
# 4. KOBIS API 요청
# =========================================================

@st.cache_data(ttl=600, show_spinner=False)
def fetch_weekly_api(target_date_text, api_key):

    target_date = datetime.strptime(
        target_date_text,
        "%Y%m%d"
    ).date()

    params = {
        "key": api_key,
        "targetDt": target_date.strftime("%Y%m%d"),
        "weekGb": "0",
        "itemPerPage": "10"
    }

    response = requests.get(
        API_URL,
        params=params,
        timeout=20
    )

    response.raise_for_status()

    data = response.json()

    result = data.get("boxOfficeResult")

    if not result:
        raise ValueError("박스오피스 결과가 없습니다.")

    return {
        "show_range": result.get("showRange", ""),
        "year_week": result.get("yearWeekTime", ""),
        "movies": result.get("weeklyBoxOfficeList", [])
    }


# =========================================================
# 5. API 요청 및 재시도
# =========================================================

def request_weekly_data(target_date):

    target_text = target_date.strftime("%Y%m%d")

    last_error = "알 수 없는 오류"

    for attempt in range(MAX_RETRIES + 1):

        try:

            result = fetch_weekly_api(
                target_text,
                API_KEY
            )

            return result, None, attempt + 1

        except requests.exceptions.Timeout:

            last_error = "요청 시간 초과"

        except requests.exceptions.RequestException:

            last_error = "API 요청 실패"

        except ValueError:

            last_error = "응답 데이터 처리 실패"

        except Exception:

            last_error = "데이터 처리 오류"

        if attempt < MAX_RETRIES:
            time.sleep(1.0)

    return None, last_error, MAX_RETRIES + 1


# =========================================================
# 6. 주간 데이터 정리
# =========================================================

def process_weekly_data(api_result, target_date):

    rows = []
    conversion_errors = 0

    show_range = api_result["show_range"]
    year_week = api_result["year_week"]

    start_date, end_date = parse_show_range(show_range)

    if show_range:

        period_key = "range_" + show_range

    elif year_week:

        period_key = "week_" + str(year_week)

    else:

        period_key = (
            "date_" + target_date.strftime("%Y%m%d")
        )

    for movie in api_result["movies"]:

        movie_code = str(
            movie.get("movieCd", "")
        ).strip()

        if not movie_code:
            conversion_errors += 1
            continue

        rank = convert_number(movie.get("rank"))
        weekly_audience = convert_number(movie.get("audiCnt"))
        total_audience = convert_number(movie.get("audiAcc"))

        open_date_raw = movie.get("openDt", "")
        open_date = parse_date(open_date_raw)

        if movie.get("rank") not in (None, "") and rank is None:
            conversion_errors += 1

        if movie.get("audiCnt") not in (None, "") and weekly_audience is None:
            conversion_errors += 1

        if movie.get("audiAcc") not in (None, "") and total_audience is None:
            conversion_errors += 1

        if open_date_raw and open_date is None:
            conversion_errors += 1

        rows.append({
            "집계 기간": show_range,
            "연도-주차": year_week,
            "집계 기간 키": period_key,
            "기간 시작일": start_date,
            "기간 종료일": end_date,
            "기준 날짜": target_date,
            "순위": rank,
            "영화 코드": movie_code,
            "영화 이름": movie.get("movieNm", ""),
            "개봉일": open_date,
            "주간 관객 수": weekly_audience,
            "누적 관객 수": total_audience
        })

    return rows, conversion_errors


# =========================================================
# 7. 개봉 후 주차 계산
# =========================================================

def get_release_week(open_date, period_start):

    if open_date is None or period_start is None:
        return None

    # 개봉일이 포함된 월요일을 1주차 시작일로 설정
    release_monday = (
        open_date - timedelta(days=open_date.weekday())
    )

    difference = (
        period_start - release_monday
    ).days

    if difference < 0:
        return None

    if difference % 7 != 0:
        return None

    return difference // 7 + 1


# =========================================================
# 8. 역주행 영화 분석
# =========================================================

def analyze_rebound_movies(df):

    if df.empty:

        return pd.DataFrame(), {
            "분석 대상 영화 수": 0,
            "조건 미충족 영화 수": 0,
            "초반 관객 수 제외 영화 수": 0,
            "역주행 후보 수": 0
        }

    work = df.copy()

    work = work[
        work["영화 코드"].notna()
        & (work["영화 코드"] != "")
    ].copy()

    work["개봉 후 주차"] = work.apply(
        lambda row: get_release_week(
            row["개봉일"],
            row["기간 시작일"]
        ),
        axis=1
    )

    # 첫 8주 기록만 사용
    work = work[
        work["개봉 후 주차"].between(1, 8)
    ].copy()

    # 관객 수를 숫자로 변환한 기록만 분석
    work = work[
        work["주간 관객 수"].notna()
    ].copy()

    work = work.sort_values(
        by=["영화 코드", "개봉 후 주차", "기간 시작일"]
    )

    work = work.drop_duplicates(
        subset=["영화 코드", "개봉 후 주차"],
        keep="last"
    )

    result_rows = []

    condition_fail_count = 0
    zero_or_invalid_initial_count = 0
    analyzed_movie_count = 0

    for movie_code, group in work.groupby("영화 코드"):

        weekly_data = {}

        for _, row in group.iterrows():

            week_number = int(row["개봉 후 주차"])

            weekly_data[week_number] = {
                "관객 수": row["주간 관객 수"],
                "영화 이름": row["영화 이름"],
                "개봉일": row["개봉일"]
            }

        # 1주차와 2주차 기록이 모두 있어야 함
        if 1 not in weekly_data or 2 not in weekly_data:

            condition_fail_count += 1
            continue

        # 첫 8주 안에 기록이 4개 이상이어야 함
        if len(weekly_data) < 4:

            condition_fail_count += 1
            continue

        analyzed_movie_count += 1

        early_values = [
            weekly_data[1]["관객 수"],
            weekly_data[2]["관객 수"]
        ]

        if any(value is None for value in early_values):

            zero_or_invalid_initial_count += 1
            continue

        early_audience = max(early_values)

        if early_audience <= 0:

            zero_or_invalid_initial_count += 1
            continue

        later_values = []

        for week_number in range(3, 9):

            if week_number in weekly_data:

                audience = weekly_data[week_number]["관객 수"]

                if audience is not None:

                    later_values.append(
                        (week_number, audience)
                    )

        if not later_values:
            continue

        peak_week, peak_audience = max(
            later_values,
            key=lambda item: item[1]
        )

        increase_ratio = (
            peak_audience / early_audience
        )

        if peak_audience <= early_audience:
            continue

        first_row = group.iloc[0]

        result_rows.append({
            "영화 코드": movie_code,
            "영화 이름": first_row["영화 이름"],
            "개봉일": first_row["개봉일"],
            "초반 관객 수": early_audience,
            "정점 주차": peak_week,
            "정점 관객 수": peak_audience,
            "증가 배율": increase_ratio,
            "첫 8주 기록 수": len(weekly_data)
        })

    result_df = pd.DataFrame(result_rows)

    if not result_df.empty:

        result_df = result_df.sort_values(
            by=[
                "증가 배율",
                "정점 관객 수"
            ],
            ascending=[False, False]
        ).reset_index(drop=True)

    stats = {
        "분석 대상 영화 수": analyzed_movie_count,
        "조건 미충족 영화 수": condition_fail_count,
        "초반 관객 수 제외 영화 수": zero_or_invalid_initial_count,
        "역주행 후보 수": len(result_df)
    }

    return result_df, stats


# =========================================================
# 9. 선택 영화의 첫 20주 데이터 구성
# =========================================================

def get_movie_first_20_weeks(df, movie_code):

    columns = [
        "영화 이름",
        "주차",
        "주 시작일",
        "순위",
        "주간 관객 수"
    ]

    if df.empty:
        return pd.DataFrame(columns=columns)

    movie_data = df[
        df["영화 코드"] == movie_code
    ].copy()

    if movie_data.empty:
        return pd.DataFrame(columns=columns)

    # 개봉 후 주차 계산
    movie_data["개봉 후 주차"] = movie_data.apply(
        lambda row: get_release_week(
            row["개봉일"],
            row["기간 시작일"]
        ),
        axis=1
    )

    movie_data = movie_data[
        movie_data["개봉 후 주차"].between(1, 20)
    ].copy()

    # 같은 영화의 같은 주차 중복 제거
    movie_data = movie_data.sort_values(
        by=["개봉 후 주차", "기간 시작일"]
    )

    movie_data = movie_data.drop_duplicates(
        subset=["개봉 후 주차"],
        keep="last"
    )

    # 실제 기록이 있는 주차만 딕셔너리에 저장
    actual_records = {}

    for _, row in movie_data.iterrows():

        week_number = int(row["개봉 후 주차"])

        actual_records[week_number] = {
            "영화 이름": row["영화 이름"],
            "주 시작일": row["기간 시작일"],
            "순위": row["순위"],
            "주간 관객 수": row["주간 관객 수"]
        }

    # 1~20주차를 모두 만들되 기록이 없으면 None으로 유지
    result_rows = []

    movie_name = movie_data["영화 이름"].iloc[0]

    for week_number in range(1, 21):

        record = actual_records.get(week_number)

        if record is None:

            result_rows.append({
                "영화 이름": movie_name,
                "주차": week_number,
                "주 시작일": None,
                "순위": None,
                "주간 관객 수": None
            })

        else:

            result_rows.append({
                "영화 이름": record["영화 이름"],
                "주차": week_number,
                "주 시작일": record["주 시작일"],
                "순위": record["순위"],
                "주간 관객 수": record["주간 관객 수"]
            })

    return pd.DataFrame(result_rows)


# =========================================================
# 10. 분석 기간 설정
# =========================================================

st.divider()
st.subheader("분석 기간 설정")

years = st.selectbox(
    "수집할 기간",
    options=list(range(1, 11)),
    index=4,
    format_func=lambda x: f"{x}년"
)

planned_requests = years * 52

estimated_seconds = (
    planned_requests * ESTIMATED_SECONDS_PER_REQUEST
)

estimated_minutes = estimated_seconds / 60

st.write(f"예상 요청 횟수: {planned_requests:,}회")

st.write(
    f"예상 소요 시간: 약 {estimated_minutes:.1f}분"
)

st.caption(
    "요청당 약 2초를 기준으로 계산한 예상 시간입니다. "
    "실제 소요 시간은 API 응답 속도와 재시도 횟수에 따라 달라집니다."
)


# =========================================================
# 11. 데이터 수집 버튼
# =========================================================

start_button = st.button(
    "주간 박스오피스 데이터 수집 및 분석",
    type="primary",
    use_container_width=True
)


# =========================================================
# 12. 데이터 수집 실행
# =========================================================

if start_button:

    today = datetime.now(KST).date()

    # 가장 최근에 끝난 일요일
    last_sunday = (
        today - timedelta(days=today.weekday() + 1)
    )

    total_weeks = planned_requests

    all_rows = []
    all_periods = []
    failed_weeks = []

    request_count = 0
    success_count = 0
    fail_count = 0
    retry_count = 0
    conversion_error_count = 0

    seen_periods = set()

    progress_bar = st.progress(0)
    status_text = st.empty()
    count_text = st.empty()

    for i in range(total_weeks):

        target_date = (
            last_sunday - timedelta(days=7 * i)
        )

        status_text.text(
            f"{i + 1:,}/{total_weeks:,}주 "
            f"데이터 요청 중: {target_date}"
        )

        result, error, attempts = request_weekly_data(
            target_date
        )

        request_count += attempts
        retry_count += max(0, attempts - 1)

        if error:

            fail_count += 1

            failed_weeks.append({
                "기준 날짜": target_date.strftime("%Y-%m-%d"),
                "오류": error,
                "시도 횟수": attempts
            })

        else:

            success_count += 1

            rows, errors = process_weekly_data(
                result,
                target_date
            )

            conversion_error_count += errors

            if rows:

                period_key = rows[0]["집계 기간 키"]

                if period_key not in seen_periods:

                    seen_periods.add(period_key)

                    all_rows.extend(rows)

                    start_date, end_date = parse_show_range(
                        result["show_range"]
                    )

                    all_periods.append({
                        "집계 기간": result["show_range"],
                        "집계 기간 키": period_key,
                        "기간 시작일": start_date,
                        "기간 종료일": end_date,
                        "기준 날짜": target_date
                    })

        progress_bar.progress(
            (i + 1) / total_weeks
        )

        count_text.markdown(
            f"요청 시도 횟수: {request_count:,}회 | "
            f"성공한 주: {success_count:,}주 | "
            f"실패한 주: {fail_count:,}주"
        )

        if i < total_weeks - 1:
            time.sleep(REQUEST_INTERVAL)

    status_text.empty()
    progress_bar.empty()
    count_text.empty()

    result_df = pd.DataFrame(all_rows)

    if not result_df.empty:

        result_df = result_df.drop_duplicates(
            subset=["집계 기간 키", "영화 코드"],
            keep="first"
        )

        result_df = result_df.sort_values(
            by=["기간 시작일", "순위"],
            ascending=[False, True],
            na_position="last"
        ).reset_index(drop=True)

    valid_starts = [
        p["기간 시작일"]
        for p in all_periods
        if p["기간 시작일"] is not None
    ]

    valid_ends = [
        p["기간 종료일"]
        for p in all_periods
        if p["기간 종료일"] is not None
    ]

    if valid_starts and valid_ends:

        actual_start = min(valid_starts)
        actual_end = max(valid_ends)

    else:

        actual_start = None
        actual_end = None

    fetched_at = datetime.now(KST)

    st.session_state["rebound_data"] = result_df
    st.session_state["rebound_periods"] = all_periods

    st.session_state["rebound_stats"] = {
        "계획한 주 수": total_weeks,
        "요청 시도 횟수": request_count,
        "성공한 주 수": success_count,
        "실패한 주 수": fail_count,
        "재시도 횟수": retry_count,
        "변환 실패 수": conversion_error_count,
        "서로 다른 주 수": len(all_periods),
        "실패 목록": failed_weeks,
        "실제 시작일": actual_start,
        "실제 종료일": actual_end,
        "수집 시각": fetched_at,
        "수집 기간": years
    }

    st.success("데이터 수집이 완료되었습니다.")


# =========================================================
# 13. 저장된 데이터 확인
# =========================================================

if "rebound_data" not in st.session_state:

    st.info(
        "분석 기간을 선택하고 데이터 수집 및 분석 버튼을 눌러 주세요."
    )

    st.stop()


df = st.session_state["rebound_data"]
stats = st.session_state["rebound_stats"]


# =========================================================
# 14. 데이터 수집 현황
# =========================================================

st.divider()
st.header("데이터 수집 현황")

col1, col2, col3, col4 = st.columns(4)

col1.metric(
    "요청 시도 횟수",
    f"{stats['요청 시도 횟수']:,}"
)

col2.metric(
    "성공한 주 수",
    f"{stats['성공한 주 수']:,}"
)

col3.metric(
    "실패한 주 수",
    f"{stats['실패한 주 수']:,}"
)

col4.metric(
    "서로 다른 집계 기간",
    f"{stats['서로 다른 주 수']:,}"
)

col5, col6, col7, col8 = st.columns(4)

col5.metric(
    "영화 수",
    f"{df['영화 코드'].nunique():,}" if not df.empty else "0"
)

col6.metric(
    "전체 데이터 행 수",
    f"{len(df):,}"
)

col7.metric(
    "재시도 횟수",
    f"{stats['재시도 횟수']:,}"
)

col8.metric(
    "값 변환 실패",
    f"{stats['변환 실패 수']:,}"
)

st.caption(
    "데이터 수집 시각: "
    + stats["수집 시각"].strftime("%Y-%m-%d %H:%M:%S")
    + " (한국 시간)"
)

if (
    stats["실제 시작일"] is not None
    and stats["실제 종료일"] is not None
):

    st.write(
        "실제 수집 기간: "
        + stats["실제 시작일"].strftime("%Y-%m-%d")
        + " ~ "
        + stats["실제 종료일"].strftime("%Y-%m-%d")
    )

else:

    st.warning("실제 집계 기간을 확인할 수 없습니다.")

st.write(
    f"서로 다른 집계 기간 수: {stats['서로 다른 주 수']}주"
)


# =========================================================
# 15. 실패한 주 확인
# =========================================================

if stats["실패 목록"]:

    with st.expander("불러오지 못한 주 확인"):

        st.dataframe(
            pd.DataFrame(stats["실패 목록"]),
            use_container_width=True,
            hide_index=True
        )

        st.caption(
            "실패한 주는 관객 수 0으로 처리하지 않았으며 "
            "분석 데이터에도 추가하지 않았습니다."
        )


# =========================================================
# 16. 전체 데이터 표
# =========================================================

st.divider()
st.header("수집된 주간 박스오피스 데이터")

if df.empty:

    st.warning("수집된 데이터가 없습니다.")

else:

    display_df = df.copy()

    display_df["기간 시작일"] = (
        display_df["기간 시작일"].apply(format_date)
    )

    display_df["기간 종료일"] = (
        display_df["기간 종료일"].apply(format_date)
    )

    display_df["개봉일"] = (
        display_df["개봉일"].apply(format_date)
    )

    st.dataframe(
        display_df[
            [
                "집계 기간",
                "순위",
                "영화 코드",
                "영화 이름",
                "개봉일",
                "주간 관객 수",
                "누적 관객 수"
            ]
        ],
        use_container_width=True,
        hide_index=True
    )


# =========================================================
# 17. 역주행 분석
# =========================================================

st.divider()
st.header("역주행 영화 분석")

rebound_df, analysis_stats = analyze_rebound_movies(df)

st.info(
    "이 결과는 역주행을 확정한 것이 아니라, "
    "설정한 관객 수 비교 조건에 따라 찾아낸 역주행 후보입니다. "
    "주간 박스오피스 API에는 매주 상위 10편의 영화만 포함되므로 "
    "순위표에 나타나지 않은 영화의 해당 주 관객 수는 확인할 수 없습니다."
)

st.markdown(
    """
    분석 기준

    1. 개봉일이 포함된 월요일을 개봉 1주차로 설정합니다.
    2. 개봉 후 1주차와 2주차 기록이 모두 있어야 합니다.
    3. 개봉 후 첫 8주 안에 기록이 4개 이상 있어야 합니다.
    4. 1주차와 2주차 중 큰 관객 수를 초반 관객 수로 사용합니다.
    5. 3주차부터 8주차까지 중 가장 큰 관객 수를 이후 최고 관객 수로 사용합니다.
    6. 이후 최고 관객 수가 초반 관객 수보다 큰 영화만 후보로 선정합니다.
    """
)

col1, col2, col3 = st.columns(3)

col1.metric(
    "분석 조건 충족 영화",
    f"{analysis_stats['분석 대상 영화 수']:,}편"
)

col2.metric(
    "초반 관객 수 계산 제외",
    f"{analysis_stats['초반 관객 수 제외 영화 수']:,}편"
)

col3.metric(
    "역주행 후보",
    f"{analysis_stats['역주행 후보 수']:,}편"
)

st.caption(
    "분석 조건 미충족 영화: "
    f"{analysis_stats['조건 미충족 영화 수']:,}편"
)

st.caption(
    "초반 관객 수가 0이거나 유효하지 않아 "
    "증가 배율을 계산하지 못한 영화는 제외했습니다."
)


# =========================================================
# 18. 역주행 후보 TOP 10 표
# =========================================================

st.divider()
st.subheader("역주행 후보 TOP 10")

top10 = pd.DataFrame()

if rebound_df.empty:

    st.warning(
        "현재 수집된 데이터에서 역주행 후보를 찾지 못했습니다."
    )

else:

    top10 = rebound_df.head(10).copy()

    table_df = top10.copy()

    table_df.insert(
        0,
        "순위",
        range(1, len(table_df) + 1)
    )

    table_df["개봉일"] = (
        table_df["개봉일"].apply(format_date)
    )

    table_df["초반 관객 수"] = (
        table_df["초반 관객 수"].apply(format_number)
    )

    table_df["정점 관객 수"] = (
        table_df["정점 관객 수"].apply(format_number)
    )

    table_df["정점 주차"] = (
        table_df["정점 주차"].apply(
            lambda x: f"{int(x)}주차"
        )
    )

    table_df["증가 배율"] = (
        table_df["증가 배율"].apply(
            lambda x: f"{x:.2f}배"
        )
    )

    st.dataframe(
        table_df[
            [
                "순위",
                "영화 이름",
                "개봉일",
                "초반 관객 수",
                "정점 주차",
                "정점 관객 수",
                "증가 배율"
            ]
        ],
        use_container_width=True,
        hide_index=True
    )


# =========================================================
# 19. 역주행 후보 증가 배율 가로 막대그래프
# =========================================================

if not top10.empty:

    st.divider()
    st.subheader("역주행 후보 증가 배율 비교")

    chart_df = top10.copy()

    chart_df["개봉일 표시"] = (
        chart_df["개봉일"].apply(format_date)
    )

    chart_df["정점 주차 표시"] = (
        chart_df["정점 주차"].apply(
            lambda x: f"{int(x)}주차"
        )
    )

    # 큰 값이 위쪽에 표시되도록 정렬
    chart_df = chart_df.sort_values(
        "증가 배율",
        ascending=True
    )

    fig = px.bar(
        chart_df,
        x="증가 배율",
        y="영화 이름",
        orientation="h",
        custom_data=[
            "개봉일 표시",
            "초반 관객 수",
            "정점 주차 표시",
            "정점 관객 수"
        ],
        title=(
            "역주행 후보 증가 배율 TOP 10"
            f"<br><sup>수집 기간: {stats['수집 기간']}년"
            f" · 실제 수집 주 수: {stats['서로 다른 주 수']}주</sup>"
        )
    )

    fig.update_traces(
        hovertemplate=(
            "<b>%{y}</b><br>"
            "개봉일: %{customdata[0]}<br>"
            "초반 관객 수: %{customdata[1]:,}명<br>"
            "정점 주차: %{customdata[2]}<br>"
            "정점 관객 수: %{customdata[3]:,}명<br>"
            "증가 배율: %{x:.2f}배"
            "<extra></extra>"
        )
    )

    fig.update_layout(
        xaxis_title="이후 최고 관객 수 / 초반 관객 수",
        yaxis_title="영화 이름",
        height=550,
        yaxis={
            "categoryorder": "array",
            "categoryarray": chart_df["영화 이름"].tolist()
        }
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# =========================================================
# 20. 후보 영화 선택 및 첫 20주 그래프
# =========================================================

st.divider()
st.header("선택한 영화의 개봉 후 첫 20주 관객 추이")

if top10.empty:

    st.info(
        "선택할 수 있는 역주행 후보가 없습니다."
    )

else:

    # 영화 이름이 중복될 수 있으므로 영화 코드를 기준으로 선택
    candidate_options = top10["영화 코드"].tolist()

    candidate_names = {
        row["영화 코드"]: (
            f"{row['영화 이름']} "
            f"(개봉일: {format_date(row['개봉일'])}, "
            f"코드: {row['영화 코드']})"
        )
        for _, row in top10.iterrows()
    }

    selected_code = st.selectbox(
        "분석할 역주행 후보를 선택하세요.",
        options=candidate_options,
        format_func=lambda code: candidate_names[code],
        key="selected_rebound_movie"
    )

    selected_movie = top10[
        top10["영화 코드"] == selected_code
    ].iloc[0]

    st.write(
        f"선택한 영화: **{selected_movie['영화 이름']}**"
    )

    st.caption(
        f"개봉일: {format_date(selected_movie['개봉일'])} · "
        f"초반 관객 수: {selected_movie['초반 관객 수']:,}명 · "
        f"정점: {int(selected_movie['정점 주차'])}주차 · "
        f"정점 관객 수: {selected_movie['정점 관객 수']:,}명 · "
        f"증가 배율: {selected_movie['증가 배율']:.2f}배"
    )

    first20_df = get_movie_first_20_weeks(
        df,
        selected_code
    )

    # 실제 기록이 있는 주차 수
    available_count = first20_df[
        first20_df["주간 관객 수"].notna()
    ].shape[0]

    st.write(
        f"첫 20주 중 확인된 기록: {available_count}주"
    )

    # Plotly 꺾은선그래프
    # 기록이 없는 주는 None으로 두어 선이 연결되지 않게 함
    x_values = first20_df["주차"].tolist()

    y_values = [
        (
            float(value)
            if pd.notna(value)
            else None
        )
        for value in first20_df["주간 관객 수"]
    ]

    custom_data = []

    for _, row in first20_df.iterrows():

        custom_data.append([
            row["영화 이름"],
            int(row["주차"]),
            format_date(row["주 시작일"]),
            (
                int(row["순위"])
                if pd.notna(row["순위"])
                else "기록 없음"
            ),
            (
                int(row["주간 관객 수"])
                if pd.notna(row["주간 관객 수"])
                else "기록 없음"
            )
        ])

    fig_line = go.Figure()

    fig_line.add_trace(
        go.Scatter(
            x=x_values,
            y=y_values,
            mode="lines+markers",
            name=selected_movie["영화 이름"],
            connectgaps=False,
            customdata=custom_data,
            line=dict(width=3),
            marker=dict(size=8),
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "주차: %{customdata[1]}주차<br>"
                "주 시작일: %{customdata[2]}<br>"
                "순위: %{customdata[3]}<br>"
                "주간 관객 수: %{customdata[4]:,}명"
                "<extra></extra>"
            )
        )
    )

    fig_line.update_layout(
        title=(
            f"{selected_movie['영화 이름']} "
            "개봉 후 첫 20주 주간 관객 수"
        ),
        xaxis_title="개봉 후 주차",
        yaxis_title="주간 관객 수 (명)",
        height=550,
        hovermode="closest"
    )

    fig_line.update_xaxes(
        tickmode="linear",
        tick0=1,
        dtick=1,
        range=[0.5, 20.5]
    )

    fig_line.update_yaxes(
        rangemode="tozero",
        separatethousands=True
    )

    st.plotly_chart(
        fig_line,
        use_container_width=True
    )

    st.caption(
        "기록이 없는 주차는 빈 값으로 표시하며, "
        "해당 구간을 0명으로 바꾸거나 선으로 연결하지 않습니다. "
        "마우스를 올리면 영화 이름, 주차, 주 시작일, "
        "순위와 주간 관객 수를 확인할 수 있습니다."
    )

    # 선택한 영화의 20주 상세 기록
    with st.expander("선택한 영화의 첫 20주 상세 기록"):

        detail_df = first20_df.copy()

        detail_df["주차"] = (
            detail_df["주차"].apply(
                lambda x: f"{int(x)}주차"
            )
        )

        detail_df["주 시작일"] = (
            detail_df["주 시작일"].apply(format_date)
        )

        detail_df["순위"] = detail_df["순위"].apply(
            lambda x: (
                f"{int(x)}위"
                if pd.notna(x)
                else "기록 없음"
            )
        )

        detail_df["주간 관객 수"] = (
            detail_df["주간 관객 수"].apply(format_number)
        )

        st.dataframe(
            detail_df[
                [
                    "영화 이름",
                    "주차",
                    "주 시작일",
                    "순위",
                    "주간 관객 수"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )


# =========================================================
# 21. 전체 역주행 후보 데이터
# =========================================================

if not rebound_df.empty:

    with st.expander("전체 역주행 후보 확인"):

        full_result = rebound_df.copy()

        full_result["개봉일"] = (
            full_result["개봉일"].apply(format_date)
        )

        st.dataframe(
            full_result[
                [
                    "영화 코드",
                    "영화 이름",
                    "개봉일",
                    "초반 관객 수",
                    "정점 주차",
                    "정점 관객 수",
                    "증가 배율",
                    "첫 8주 기록 수"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )


# =========================================================
# 22. 최종 안내
# =========================================================

st.divider()

st.info(
    "역주행 후보는 정해 둔 관객 수 비교 조건으로 선별한 결과이며 "
    "실제 흥행 역주행을 확정하는 지표는 아닙니다. "
    "주간 박스오피스 API는 매주 상위 10편의 기록만 제공하므로 "
    "순위표에 나타나지 않은 주차의 관객 수는 확인할 수 없습니다. "
    "따라서 기록이 없는 주는 0명으로 처리하지 않습니다."
)

st.caption(
    "API 응답은 10분간 캐시됩니다. "
    "수집 데이터는 현재 Streamlit 세션에서 사용하며 "
    "파일 업로드 및 다운로드 기능은 제공하지 않습니다."
)
