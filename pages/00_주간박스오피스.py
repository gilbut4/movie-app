
import streamlit as st
import requests
import pandas as pd
import plotly.express as px

from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo


# --------------------------------------------------
# 기본 설정
# --------------------------------------------------

st.set_page_config(
    page_title="주간 박스오피스 분석",
    page_icon="🎬",
    layout="wide"
)

KST = ZoneInfo("Asia/Seoul")

API_URL = (
    "https://www.kobis.or.kr/kobisopenapi/"
    "webservice/rest/boxoffice/"
    "searchWeeklyBoxOfficeList.json"
)

st.title("🎬 주간 박스오피스 분석")
st.caption("영화진흥위원회 KOBIS 주간 박스오피스 데이터")


# --------------------------------------------------
# API 키 확인
# --------------------------------------------------

try:
    API_KEY = st.secrets["KOBIS_KEY"]
except Exception:
    st.error(
        "KOBIS API 키를 찾을 수 없습니다.\n\n"
        "Streamlit Cloud의 Settings → Secrets에서 "
        "KOBIS_KEY를 설정해 주세요."
    )
    st.stop()


# --------------------------------------------------
# 데이터 변환 함수
# --------------------------------------------------

def convert_number(value):
    """숫자 문자열을 정수로 변환"""
    try:
        if value is None or value == "":
            return None

        return int(float(str(value).replace(",", "")))

    except (ValueError, TypeError):
        return None


def parse_date(value):
    """날짜 문자열을 date 객체로 변환"""
    if not value:
        return None

    value = str(value).strip()

    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    return None


def parse_show_range(show_range):
    """
    KOBIS 집계 기간을 시작일과 종료일로 변환.

    예: 2026-12-07~2026-12-13
    """

    if not show_range:
        return None, None

    parts = str(show_range).split("~")

    if len(parts) != 2:
        return None, None

    start_date = parse_date(parts[0].strip())
    end_date = parse_date(parts[1].strip())

    return start_date, end_date


def format_date(value):
    if value is None or pd.isna(value):
        return "-"

    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")

    return str(value)


def format_period(start_date, end_date, fallback="-"):
    if start_date and end_date:
        return (
            f"{start_date.strftime('%Y-%m-%d')} ~ "
            f"{end_date.strftime('%Y-%m-%d')}"
        )

    return fallback


def safe_int(value):
    return int(value) if pd.notna(value) else 0


# --------------------------------------------------
# KOBIS 주간 박스오피스 API 요청
# --------------------------------------------------

def get_weekly_boxoffice(target_date):
    params = {
        "key": API_KEY,
        "targetDt": target_date.strftime("%Y%m%d"),
        "weekGb": "0",
        "itemPerPage": "10"
    }

    try:
        response = requests.get(
            API_URL,
            params=params,
            timeout=15
        )

        response.raise_for_status()

        data = response.json()

        result = data.get("boxOfficeResult", {})

        if not result:
            return None, "API 응답에 박스오피스 결과가 없습니다."

        movies = result.get("weeklyBoxOfficeList", [])

        show_range = result.get("showRange", "")
        year_week = result.get("yearWeekTime", "")

        return {
            "movies": movies,
            "show_range": show_range,
            "year_week": year_week,
            "target_date": target_date
        }, None

    except requests.exceptions.Timeout:
        return None, "요청 시간 초과"

    except requests.exceptions.RequestException:
        return None, "API 요청 실패"

    except ValueError:
        return None, "JSON 데이터 변환 실패"

    except Exception:
        return None, "데이터 처리 중 오류"


# --------------------------------------------------
# 영화 데이터 정리
# --------------------------------------------------

def process_movies(api_result, period_key):
    rows = []
    conversion_errors = 0

    show_range = api_result["show_range"]
    year_week = api_result["year_week"]
    target_date = api_result["target_date"]

    start_date, end_date = parse_show_range(show_range)

    for movie in api_result["movies"]:

        movie_code = str(movie.get("movieCd", "")).strip()

        if not movie_code:
            conversion_errors += 1
            continue

        rank = convert_number(movie.get("rank"))
        weekly_audience = convert_number(movie.get("audiCnt"))
        total_audience = convert_number(movie.get("audiAcc"))

        open_date = parse_date(movie.get("openDt"))

        if rank is None:
            conversion_errors += 1

        if weekly_audience is None:
            conversion_errors += 1

        if total_audience is None:
            conversion_errors += 1

        if movie.get("openDt") and open_date is None:
            conversion_errors += 1

        rows.append({
            "집계 기간": show_range,
            "연도-주차": year_week,
            "집계 기간 키": period_key,
            "기간 시작일": start_date,
            "기간 종료일": end_date,
            "기준 날짜": target_date,
            "영화 코드": movie_code,
            "영화 이름": movie.get("movieNm", ""),
            "개봉일": open_date,
            "순위": rank,
            "주간 관객 수": weekly_audience,
            "누적 관객 수": total_audience
        })

    return rows, conversion_errors


# --------------------------------------------------
# 영화별 누적 관객 수 상위 10편
# --------------------------------------------------

def analyze_top_movies(df):

    if df.empty:
        return pd.DataFrame()

    work = df.copy()

    work = work[
        work["영화 코드"].notna()
        & (work["영화 코드"] != "")
    ]

    if work.empty:
        return pd.DataFrame()

    # 영화별 등장 주 수 계산
    week_counts = (
        work.groupby("영화 코드")["집계 기간 키"]
        .nunique()
        .rename("순위표 등장 주 수")
    )

    # 가장 최근 집계 기간의 기록을 우선
    work = work.sort_values(
        by=["기간 종료일", "기준 날짜"],
        ascending=[False, False],
        na_position="last"
    )

    latest = work.drop_duplicates(
        subset=["영화 코드"],
        keep="first"
    ).copy()

    latest = latest.merge(
        week_counts,
        on="영화 코드",
        how="left"
    )

    latest = latest.dropna(subset=["누적 관객 수"])

    latest["누적 관객 수"] = latest["누적 관객 수"].astype(int)

    latest = latest.sort_values(
        "누적 관객 수",
        ascending=False
    ).head(10)

    return latest


# --------------------------------------------------
# 집계 기간별 1위 영화 분석
# --------------------------------------------------

def analyze_weekly_winners(df, periods):
    """
    집계 기간별 1위 영화를 찾고,
    영화별 전체 1위 횟수와 최장 연속 1위 기간을 계산한다.

    연속 여부는 실제 집계 종료일 간격이 7일인지 확인한다.
    수집 실패 또는 누락된 주가 있으면 연속 기간을 끊는다.
    """

    if df.empty or not periods:
        return pd.DataFrame()

    # 실제 수집된 집계 기간을 시간순으로 정렬
    period_list = sorted(
        periods,
        key=lambda x: (
            x["end_date"] or x["target_date"],
            x["start_date"] or x["target_date"]
        )
    )

    # 각 집계 기간의 1위 영화 찾기
    winners = {}

    for period in period_list:

        period_key = period["period_key"]

        period_data = df[
            df["집계 기간 키"] == period_key
        ]

        first_place = period_data[
            period_data["순위"] == 1
        ]

        if first_place.empty:
            winners[period_key] = None
            continue

        # 같은 기간에 1위 기록이 여러 개라면 첫 번째 기록 사용
        winner = first_place.iloc[0]

        winners[period_key] = {
            "영화 코드": winner["영화 코드"],
            "영화 이름": winner["영화 이름"],
            "개봉일": winner["개봉일"]
        }

    # 영화별 전체 1위 횟수 계산
    total_wins = {}

    for winner in winners.values():

        if winner is None:
            continue

        code = winner["영화 코드"]

        total_wins[code] = total_wins.get(code, 0) + 1

    # 영화별 최장 연속 1위 기간 계산
    movie_info = {}

    current_streak = {}
    max_streak = {}

    previous_period = None

    for period in period_list:

        period_key = period["period_key"]

        current_end = period["end_date"]
        current_start = period["start_date"]
        current_target = period["target_date"]

        # 이전 기간과 실제로 연속된 주인지 확인
        is_consecutive_period = False

        if previous_period is not None:

            previous_end = previous_period["end_date"]
            previous_target = previous_period["target_date"]

            if current_start is not None and previous_period["start_date"] is not None:
                # 주간 집계 기간이 정확히 7일 간격인지 확인
                is_consecutive_period = (
                    current_start - previous_period["start_date"]
                ).days == 7

            elif current_end is not None and previous_end is not None:
                is_consecutive_period = (
                    current_end - previous_end
                ).days == 7

            else:
                # 집계 기간 날짜를 얻을 수 없는 경우 기준 날짜 사용
                is_consecutive_period = (
                    current_target - previous_target
                ).days == 7

        # 기간이 연속되지 않으면 기존 연속 기록 초기화
        if not is_consecutive_period:
            current_streak = {}

        winner = winners.get(period_key)

        # 해당 주에 1위 영화가 없으면 모든 연속 기록 종료
        if winner is None:
            current_streak = {}

        else:
            code = winner["영화 코드"]

            # 현재 영화의 연속 1위 횟수 증가
            current_streak[code] = current_streak.get(code, 0) + 1

            # 최장 연속 기록 갱신
            max_streak[code] = max(
                max_streak.get(code, 0),
                current_streak[code]
            )

            movie_info[code] = {
                "영화 이름": winner["영화 이름"],
                "개봉일": winner["개봉일"]
            }

        previous_period = period

    # 결과 데이터프레임 구성
    rows = []

    for code, count in total_wins.items():

        info = movie_info.get(code, {})

        rows.append({
            "영화 코드": code,
            "영화 이름": info.get("영화 이름", ""),
            "개봉일": info.get("개봉일"),
            "전체 1위 횟수": count,
            "가장 긴 연속 1위 기간": max_streak.get(code, 0)
        })

    result = pd.DataFrame(rows)

    if result.empty:
        return result

    # 최장 연속 1위 기간 우선, 동률이면 전체 1위 횟수 우선
    result = result.sort_values(
        by=[
            "가장 긴 연속 1위 기간",
            "전체 1위 횟수",
            "영화 이름"
        ],
        ascending=[False, False, True]
    )

    return result.head(10).reset_index(drop=True)


# --------------------------------------------------
# 데이터 수집 설정
# --------------------------------------------------

st.subheader("📅 데이터 수집")

selected_date = st.date_input(
    "조회 기준 날짜",
    value=date.today(),
    help="선택한 날짜를 기준으로 최근 52주 데이터를 조회합니다."
)

fetch_button = st.button(
    "최근 52주 데이터 불러오기",
    type="primary"
)


# --------------------------------------------------
# 데이터 수집 실행
# --------------------------------------------------

if fetch_button:

    all_rows = []
    all_periods = []

    request_count = 0
    success_count = 0
    fail_count = 0
    conversion_error_count = 0

    failed_requests = []

    collected_period_keys = set()

    progress = st.progress(0)
    status = st.empty()

    for i in range(52):

        target_date = selected_date - timedelta(days=7 * i)

        request_count += 1

        status.text(
            f"{i + 1}/52주 데이터 요청 중: "
            f"{target_date.strftime('%Y-%m-%d')}"
        )

        api_result, error = get_weekly_boxoffice(target_date)

        if error:
            fail_count += 1

            failed_requests.append({
                "기준 날짜": target_date.strftime("%Y-%m-%d"),
                "오류": error
            })

            progress.progress((i + 1) / 52)
            continue

        success_count += 1

        show_range = api_result["show_range"]
        year_week = api_result["year_week"]

        start_date, end_date = parse_show_range(show_range)

        # 집계 기간을 기준으로 중복 제거
        if show_range:
            period_key = f"range_{show_range}"

        elif year_week:
            period_key = f"week_{year_week}"

        else:
            period_key = f"date_{target_date.strftime('%Y%m%d')}"

        if period_key in collected_period_keys:
            progress.progress((i + 1) / 52)
            continue

        collected_period_keys.add(period_key)

        # 집계 기간 정보 저장
        all_periods.append({
            "period_key": period_key,
            "show_range": show_range,
            "year_week": year_week,
            "start_date": start_date,
            "end_date": end_date,
            "target_date": target_date
        })

        rows, errors = process_movies(
            api_result,
            period_key
        )

        all_rows.extend(rows)
        conversion_error_count += errors

        progress.progress((i + 1) / 52)

    status.empty()
    progress.empty()

    # 데이터프레임 생성
    result_df = pd.DataFrame(all_rows)

    # 동일 기간·동일 영화 중복 기록 제거
    duplicate_count = 0

    if not result_df.empty:

        duplicate_count = result_df.duplicated(
            subset=["집계 기간 키", "영화 코드"]
        ).sum()

        result_df = result_df.drop_duplicates(
            subset=["집계 기간 키", "영화 코드"],
            keep="first"
        )

    # 수집 기간 정렬
    all_periods = sorted(
        all_periods,
        key=lambda x: (
            x["end_date"] or x["target_date"],
            x["start_date"] or x["target_date"]
        )
    )

    fetched_at = datetime.now(KST)

    # 세션에 데이터 저장
    st.session_state["weekly_rows"] = result_df
    st.session_state["weekly_periods"] = all_periods

    st.session_state["weekly_stats"] = {
        "요청 수": request_count,
        "성공 요청 수": success_count,
        "실패 요청 수": fail_count,
        "수집된 주 수": len(all_periods),
        "변환 실패 수": conversion_error_count,
        "중복 기록 수": int(duplicate_count),
        "실패 목록": failed_requests
    }

    st.session_state["weekly_fetched_at"] = fetched_at
    st.session_state["weekly_base_date"] = selected_date

    st.success("데이터 수집이 완료되었습니다.")


# --------------------------------------------------
# 수집 결과 확인
# --------------------------------------------------

if "weekly_rows" not in st.session_state:

    st.info(
        "먼저 '최근 52주 데이터 불러오기' 버튼을 눌러 주세요."
    )

    st.stop()


df = st.session_state["weekly_rows"]
periods = st.session_state["weekly_periods"]
stats = st.session_state["weekly_stats"]

fetched_at = st.session_state["weekly_fetched_at"]


# --------------------------------------------------
# 수집 현황
# --------------------------------------------------

st.divider()
st.subheader("📊 데이터 수집 현황")

col1, col2, col3, col4 = st.columns(4)

col1.metric("API 요청 수", stats["요청 수"])
col2.metric("성공 요청 수", stats["성공 요청 수"])
col3.metric("실패 요청 수", stats["실패 요청 수"])
col4.metric("수집된 주 수", stats["수집된 주 수"])

st.caption(
    "데이터 불러온 시각: "
    + fetched_at.strftime("%Y-%m-%d %H:%M:%S")
    + " (한국 시간)"
)

st.caption(
    f"데이터 변환 실패: {stats['변환 실패 수']}건 · "
    f"중복 기록 제거: {stats['중복 기록 수']}건"
)

if stats["실패 목록"]:

    with st.expander("실패한 API 요청 확인"):

        st.dataframe(
            pd.DataFrame(stats["실패 목록"]),
            use_container_width=True,
            hide_index=True
        )


# --------------------------------------------------
# 실제 분석 기간 표시
# --------------------------------------------------

valid_starts = [
    p["start_date"] for p in periods
    if p["start_date"] is not None
]

valid_ends = [
    p["end_date"] for p in periods
    if p["end_date"] is not None
]

if valid_starts and valid_ends:

    analysis_start = min(valid_starts)
    analysis_end = max(valid_ends)

    analysis_period_text = (
        f"{analysis_start.strftime('%Y-%m-%d')} ~ "
        f"{analysis_end.strftime('%Y-%m-%d')}"
    )

else:
    analysis_start = None
    analysis_end = None
    analysis_period_text = "집계 기간 확인 불가"


st.subheader("🗓️ 실제 분석 기간")

st.write(
    f"**{analysis_period_text}**"
    f" · 수집된 집계 기간 {len(periods)}주"
)


# --------------------------------------------------
# 전체 데이터 확인
# --------------------------------------------------

with st.expander("수집된 전체 주간 박스오피스 데이터"):

    if not df.empty:

        display_df = df.copy()

        display_df["개봉일"] = display_df["개봉일"].apply(
            format_date
        )

        st.dataframe(
            display_df[
                [
                    "집계 기간",
                    "영화 코드",
                    "영화 이름",
                    "개봉일",
                    "순위",
                    "주간 관객 수",
                    "누적 관객 수"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

    else:
        st.warning("수집된 영화 데이터가 없습니다.")


# --------------------------------------------------
# 분석 1. 누적 관객 수 상위 10편
# --------------------------------------------------

st.divider()
st.header("🏆 누적 관객 수 상위 10편")

top_movies = analyze_top_movies(df)

if top_movies.empty:

    st.warning("누적 관객 수를 분석할 데이터가 없습니다.")

else:

    audience_table = top_movies.copy()

    audience_table.insert(
        0,
        "순위",
        range(1, len(audience_table) + 1)
    )

    audience_table["개봉일"] = audience_table["개봉일"].apply(
        format_date
    )

    audience_table["기간 종료일"] = audience_table["기간 종료일"].apply(
        format_date
    )

    st.dataframe(
        audience_table[
            [
                "순위",
                "영화 이름",
                "개봉일",
                "집계 기간",
                "누적 관객 수",
                "순위표 등장 주 수"
            ]
        ],
        use_container_width=True,
        hide_index=True
    )

    chart_df = top_movies.copy()

    chart_df["개봉일 표시"] = chart_df["개봉일"].apply(
        format_date
    )

    fig = px.bar(
        chart_df.sort_values("누적 관객 수", ascending=True),
        x="누적 관객 수",
        y="영화 이름",
        orientation="h",
        custom_data=[
            "개봉일 표시",
            "집계 기간",
            "순위표 등장 주 수"
        ],
        title=(
            f"누적 관객 수 상위 10편"
            f"<br><sup>분석 기간: {analysis_period_text}"
            f" · 수집된 주 수: {len(periods)}주</sup>"
        )
    )

    fig.update_traces(
        hovertemplate=(
            "<b>%{y}</b><br>"
            "개봉일: %{customdata[0]}<br>"
            "가장 최근 집계 기간: %{customdata[1]}<br>"
            "누적 관객 수: %{x:,}명<br>"
            "순위표 등장 주 수: %{customdata[2]}주"
            "<extra></extra>"
        )
    )

    fig.update_layout(
        xaxis_title="누적 관객 수",
        yaxis_title="영화 이름",
        height=550
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# --------------------------------------------------
# 분석 2. 영화별 1위 횟수와 최장 연속 1위 기간
# --------------------------------------------------

st.divider()
st.header("🥇 영화별 주간 1위 분석")

st.write(
    "집계 기간마다 1위를 차지한 영화를 찾고, "
    "영화별 전체 1위 횟수와 최장 연속 1위 기간을 계산합니다."
)

st.caption(
    "연속 1위는 실제 집계 기간이 7일 간격으로 이어지는 경우에만 "
    "인정합니다. 중간에 수집하지 못한 주가 있으면 연속 기간이 끊깁니다."
)

winner_top10 = analyze_weekly_winners(
    df,
    periods
)


if winner_top10.empty:

    st.warning(
        "주간 1위 기록을 분석할 데이터가 없습니다."
    )

else:

    # 표에 순위 추가
    winner_table = winner_top10.copy()

    winner_table.insert(
        0,
        "순위",
        range(1, len(winner_table) + 1)
    )

    winner_table["개봉일"] = winner_table["개봉일"].apply(
        format_date
    )

    st.subheader("최장 연속 1위 영화 TOP 10")

    st.dataframe(
        winner_table[
            [
                "순위",
                "영화 이름",
                "개봉일",
                "전체 1위 횟수",
                "가장 긴 연속 1위 기간"
            ]
        ].rename(
            columns={
                "가장 긴 연속 1위 기간": "가장 긴 연속 1위 기간(주)"
            }
        ),
        use_container_width=True,
        hide_index=True
    )

    # --------------------------------------------------
    # Plotly 가로 막대그래프
    # --------------------------------------------------

    chart_df = winner_top10.copy()

    chart_df["개봉일 표시"] = chart_df["개봉일"].apply(
        format_date
    )

    chart_df = chart_df.sort_values(
        by=[
            "가장 긴 연속 1위 기간",
            "전체 1위 횟수"
        ],
        ascending=[True, True]
    )

    fig = px.bar(
        chart_df,
        x="가장 긴 연속 1위 기간",
        y="영화 이름",
        orientation="h",
        custom_data=[
            "개봉일 표시",
            "전체 1위 횟수"
        ],
        title=(
            "영화별 최장 연속 주간 1위 TOP 10"
            f"<br><sup>실제 분석 기간: {analysis_period_text}"
            f" · 수집된 주 수: {len(periods)}주</sup>"
        )
    )

    fig.update_traces(
        hovertemplate=(
            "<b>%{y}</b><br>"
            "개봉일: %{customdata[0]}<br>"
            "전체 1위 횟수: %{customdata[1]}회<br>"
            "가장 긴 연속 1위 기간: %{x}주"
            "<extra></extra>"
        )
    )

    fig.update_layout(
        xaxis_title="가장 긴 연속 1위 기간 (주)",
        yaxis_title="영화 이름",
        height=550,
        xaxis=dict(
            tickmode="linear",
            dtick=1
        )
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# --------------------------------------------------
# 집계 기간별 1위 기록 확인
# --------------------------------------------------

st.divider()
st.subheader("📋 집계 기간별 1위 영화")

winner_rows = []

for period in periods:

    period_key = period["period_key"]

    period_data = df[
        df["집계 기간 키"] == period_key
    ]

    first_place = period_data[
        period_data["순위"] == 1
    ]

    if first_place.empty:

        winner_rows.append({
            "집계 기간": period["show_range"] or "-",
            "영화 이름": "1위 기록 없음",
            "영화 코드": "-",
            "개봉일": "-"
        })

    else:

        winner = first_place.iloc[0]

        winner_rows.append({
            "집계 기간": period["show_range"] or "-",
            "영화 이름": winner["영화 이름"],
            "영화 코드": winner["영화 코드"],
            "개봉일": format_date(winner["개봉일"])
        })

if winner_rows:

    winner_detail = pd.DataFrame(winner_rows)

    winner_detail = winner_detail.sort_values(
        "집계 기간",
        ascending=False
    )

    st.dataframe(
        winner_detail,
        use_container_width=True,
        hide_index=True
    )


# --------------------------------------------------
# 안내
# --------------------------------------------------

st.divider()

st.caption(
    "※ 분석 결과는 현재 세션에서 수집한 데이터에 기반합니다. "
    "API 요청에 실패한 주는 수집된 기간에 포함되지 않으며, "
    "연속 1위 계산에서도 해당 주를 건너뛰어 연결하지 않습니다."
)
