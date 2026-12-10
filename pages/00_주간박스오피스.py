
import streamlit as st
import requests
import pandas as pd
import plotly.express as px

from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo


# ==================================================
# 1. 기본 설정
# ==================================================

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

st.title("주간 박스오피스 분석")
st.caption("영화진흥위원회 KOBIS 주간 박스오피스 데이터")


# ==================================================
# 2. API 키 확인
# ==================================================

try:
    API_KEY = st.secrets["KOBIS_KEY"]
except Exception:
    st.error(
        "KOBIS API 키를 찾을 수 없습니다.\n\n"
        "Streamlit Cloud의 Settings → Secrets에서 "
        "KOBIS_KEY를 설정해 주세요."
    )
    st.stop()


# ==================================================
# 3. 데이터 변환 함수
# ==================================================

def convert_number(value):
    try:
        if value is None or value == "":
            return None

        return int(float(str(value).replace(",", "")))

    except (ValueError, TypeError):
        return None


def parse_date(value):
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
    if not show_range:
        return None, None

    parts = str(show_range).split("~")

    if len(parts) != 2:
        return None, None

    return (
        parse_date(parts[0].strip()),
        parse_date(parts[1].strip())
    )


def format_date(value):
    if value is None or pd.isna(value):
        return "-"

    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")

    return str(value)


# ==================================================
# 4. KOBIS API 요청
# ==================================================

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

        return {
            "movies": result.get("weeklyBoxOfficeList", []),
            "show_range": result.get("showRange", ""),
            "year_week": result.get("yearWeekTime", ""),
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


# ==================================================
# 5. 영화 데이터 정리
# ==================================================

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


# ==================================================
# 6. 영화별 최신 누적 관객 수 분석
# ==================================================

def analyze_latest_audience(df):

    if df.empty:
        return pd.DataFrame()

    work = df.copy()

    work = work[
        work["영화 코드"].notna()
        & (work["영화 코드"] != "")
        & work["누적 관객 수"].notna()
    ]

    if work.empty:
        return pd.DataFrame()

    # 영화별 순위표 등장 주 수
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

    latest["누적 관객 수"] = (
        latest["누적 관객 수"].astype(int)
    )

    return latest


# ==================================================
# 7. 영화별 주간 1위 분석
# ==================================================

def analyze_weekly_winners(df, periods):

    if df.empty or not periods:
        return pd.DataFrame()

    # 집계 기간을 실제 시간 순서대로 정렬
    period_list = sorted(
        periods,
        key=lambda p: (
            p["start_date"] or p["target_date"],
            p["end_date"] or p["target_date"]
        )
    )

    # 집계 기간별 1위 영화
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

        # 영화 코드 기준으로 1위 영화 식별
        winner = first_place.iloc[0]

        winners[period_key] = {
            "영화 코드": winner["영화 코드"],
            "영화 이름": winner["영화 이름"],
            "개봉일": winner["개봉일"]
        }

    # 영화별 전체 1위 횟수와 기본 정보
    total_wins = {}
    movie_info = {}

    for winner in winners.values():

        if winner is None:
            continue

        code = winner["영화 코드"]

        total_wins[code] = total_wins.get(code, 0) + 1

        movie_info[code] = {
            "영화 이름": winner["영화 이름"],
            "개봉일": winner["개봉일"]
        }

    # 영화별 최장 연속 1위 기간
    max_streak = {}

    previous_winner_code = None
    previous_period = None
    current_streak = 0

    for period in period_list:

        period_key = period["period_key"]
        current_winner = winners.get(period_key)

        current_start = period["start_date"]
        current_end = period["end_date"]
        current_target = period["target_date"]

        is_consecutive_period = False

        if previous_period is not None:

            previous_start = previous_period["start_date"]
            previous_end = previous_period["end_date"]
            previous_target = previous_period["target_date"]

            # 집계 시작일이 정확히 7일 차이인지 확인
            if current_start and previous_start:

                is_consecutive_period = (
                    current_start - previous_start
                ).days == 7

            # 시작일이 없으면 종료일로 확인
            elif current_end and previous_end:

                is_consecutive_period = (
                    current_end - previous_end
                ).days == 7

            # 둘 다 없으면 API 요청 기준 날짜로 확인
            else:

                is_consecutive_period = (
                    current_target - previous_target
                ).days == 7

        if current_winner is None:

            # 해당 기간에 1위 데이터가 없으면 연속 기록 초기화
            current_streak = 0
            previous_winner_code = None

        else:

            current_code = current_winner["영화 코드"]

            if (
                is_consecutive_period
                and current_code == previous_winner_code
            ):
                current_streak += 1

            else:
                current_streak = 1

            max_streak[current_code] = max(
                max_streak.get(current_code, 0),
                current_streak
            )

            previous_winner_code = current_code

        previous_period = period

    # 결과 데이터 생성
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

    # 최장 연속 1위 기간이 같으면 전체 1위 횟수가 많은 영화 우선
    result = result.sort_values(
        by=[
            "가장 긴 연속 1위 기간",
            "전체 1위 횟수",
            "영화 이름"
        ],
        ascending=[False, False, True]
    ).reset_index(drop=True)

    return result


# ==================================================
# 8. 누적 관객 수 상위 10편
# ==================================================

def analyze_top_movies(latest_df):

    if latest_df.empty:
        return pd.DataFrame()

    return latest_df.sort_values(
        "누적 관객 수",
        ascending=False
    ).head(10).copy()


# ==================================================
# 9. 주간 1위 상위 10편
# ==================================================

def analyze_top_winners(winner_df):

    if winner_df.empty:
        return pd.DataFrame()

    return winner_df.sort_values(
        by=[
            "가장 긴 연속 1위 기간",
            "전체 1위 횟수",
            "영화 이름"
        ],
        ascending=[False, False, True]
    ).head(10).copy()


# ==================================================
# 10. 데이터 수집 설정
# ==================================================

st.subheader("데이터 수집")

selected_date = st.date_input(
    "조회 기준 날짜",
    value=date.today(),
    help="선택한 날짜를 기준으로 최근 52주 데이터를 조회합니다."
)

fetch_button = st.button(
    "최근 52주 데이터 불러오기",
    type="primary"
)


# ==================================================
# 11. 데이터 수집 실행
# ==================================================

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

        if show_range:
            period_key = f"range_{show_range}"

        elif year_week:
            period_key = f"week_{year_week}"

        else:
            period_key = (
                f"date_{target_date.strftime('%Y%m%d')}"
            )

        # 같은 집계 기간은 한 번만 저장
        if period_key in collected_period_keys:

            progress.progress((i + 1) / 52)
            continue

        collected_period_keys.add(period_key)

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

    result_df = pd.DataFrame(all_rows)

    duplicate_count = 0

    if not result_df.empty:

        duplicate_count = result_df.duplicated(
            subset=["집계 기간 키", "영화 코드"]
        ).sum()

        result_df = result_df.drop_duplicates(
            subset=["집계 기간 키", "영화 코드"],
            keep="first"
        )

    all_periods = sorted(
        all_periods,
        key=lambda p: (
            p["start_date"] or p["target_date"],
            p["end_date"] or p["target_date"]
        )
    )

    fetched_at = datetime.now(KST)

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


# ==================================================
# 12. 저장된 데이터 확인
# ==================================================

if "weekly_rows" not in st.session_state:

    st.info(
        "먼저 최근 52주 데이터 불러오기 버튼을 눌러 주세요."
    )

    st.stop()


df = st.session_state["weekly_rows"]
periods = st.session_state["weekly_periods"]
stats = st.session_state["weekly_stats"]
fetched_at = st.session_state["weekly_fetched_at"]


# ==================================================
# 13. 수집 현황
# ==================================================

st.divider()
st.subheader("데이터 수집 현황")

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


# ==================================================
# 14. 실제 분석 기간
# ==================================================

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
    analysis_period_text = "집계 기간 확인 불가"

st.subheader("실제 분석 기간")

st.write(
    f"{analysis_period_text} · "
    f"수집된 집계 기간 {len(periods)}주"
)


# ==================================================
# 15. 전체 수집 데이터
# ==================================================

with st.expander("수집된 전체 주간 박스오피스 데이터"):

    if not df.empty:

        display_df = df.copy()

        display_df["개봉일"] = (
            display_df["개봉일"].apply(format_date)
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


# ==================================================
# 16. 분석 실행
# ==================================================

latest_movies = analyze_latest_audience(df)

all_winners = analyze_weekly_winners(
    df,
    periods
)

top_movies = analyze_top_movies(latest_movies)

top_winners = analyze_top_winners(all_winners)


# ==================================================
# 17. 누적 관객 수 상위 10편
# ==================================================

st.divider()
st.header("누적 관객 수 상위 10편")

if top_movies.empty:

    st.warning("누적 관객 수를 분석할 데이터가 없습니다.")

else:

    audience_table = top_movies.copy()

    # 기존 API의 '순위' 열과 이름이 겹치지 않게 별도 열 사용
    audience_table.insert(
        0,
        "누적 관객 수 순위",
        range(1, len(audience_table) + 1)
    )

    audience_table["개봉일"] = (
        audience_table["개봉일"].apply(format_date)
    )

    st.dataframe(
        audience_table[
            [
                "누적 관객 수 순위",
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

    chart_df["개봉일 표시"] = (
        chart_df["개봉일"].apply(format_date)
    )

    fig = px.bar(
        chart_df.sort_values(
            "누적 관객 수",
            ascending=True
        ),
        x="누적 관객 수",
        y="영화 이름",
        orientation="h",
        custom_data=[
            "개봉일 표시",
            "집계 기간",
            "순위표 등장 주 수"
        ],
        title=(
            "누적 관객 수 상위 10편"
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


# ==================================================
# 18. 영화별 주간 1위 분석
# ==================================================

st.divider()
st.header("영화별 주간 1위 분석")

st.caption(
    "실제 집계 기간이 7일 간격으로 이어지고 "
    "같은 영화가 연속으로 1위를 차지한 경우에만 "
    "연속 1위로 계산합니다. 수집에 실패한 주나 "
    "중간에 누락된 집계 기간은 연속 기록을 끊습니다."
)

if top_winners.empty:

    st.warning("주간 1위 기록을 분석할 데이터가 없습니다.")

else:

    winner_table = top_winners.copy()

    winner_table.insert(
        0,
        "순위",
        range(1, len(winner_table) + 1)
    )

    winner_table["개봉일"] = (
        winner_table["개봉일"].apply(format_date)
    )

    winner_table = winner_table.rename(
        columns={
            "전체 1위 횟수": "전체 1위 횟수(주)",
            "가장 긴 연속 1위 기간": "가장 긴 연속 1위 기간(주)"
        }
    )

    st.dataframe(
        winner_table[
            [
                "순위",
                "영화 이름",
                "개봉일",
                "전체 1위 횟수(주)",
                "가장 긴 연속 1위 기간(주)"
            ]
        ],
        use_container_width=True,
        hide_index=True
    )

    # 가로 막대그래프
    chart_df = top_winners.copy()

    chart_df["개봉일 표시"] = (
        chart_df["개봉일"].apply(format_date)
    )

    chart_df = chart_df.sort_values(
        by=[
            "가장 긴 연속 1위 기간",
            "전체 1위 횟수",
            "영화 이름"
        ],
        ascending=[True, True, True]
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
            "전체 1위 횟수: %{customdata[1]}주<br>"
            "가장 긴 연속 1위 기간: %{x}주"
            "<extra></extra>"
        )
    )

    fig.update_layout(
        xaxis_title="가장 긴 연속 1위 기간 (주)",
        yaxis_title="영화 이름",
        height=550
    )

    fig.update_xaxes(
        tickmode="linear",
        dtick=1
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )


# ==================================================
# 19. 집계 기간별 1위 기록
# ==================================================

st.divider()
st.subheader("집계 기간별 1위 영화")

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


# ==================================================
# 20. 누적 관객 수와 주간 1위 기록 비교
# ==================================================

st.divider()
st.header("누적 관객 수와 주간 1위 기록 비교")

st.write(
    "영화별 가장 최근 누적 관객 수와 최장 연속 1위 기간의 "
    "관계를 산점도로 비교합니다."
)

if latest_movies.empty:

    comparison_df = pd.DataFrame()

else:

    if all_winners.empty:

        winner_columns = pd.DataFrame(
            columns=[
                "영화 코드",
                "전체 1위 횟수",
                "가장 긴 연속 1위 기간"
            ]
        )

    else:

        winner_columns = all_winners[
            [
                "영화 코드",
                "전체 1위 횟수",
                "가장 긴 연속 1위 기간"
            ]
        ]

    comparison_df = latest_movies.merge(
        winner_columns,
        on="영화 코드",
        how="left"
    )

    comparison_df["전체 1위 횟수"] = (
        comparison_df["전체 1위 횟수"]
        .fillna(0)
        .astype(int)
    )

    comparison_df["가장 긴 연속 1위 기간"] = (
        comparison_df["가장 긴 연속 1위 기간"]
        .fillna(0)
        .astype(int)
    )

    comparison_df["개봉일 표시"] = (
        comparison_df["개봉일"].apply(format_date)
    )

    comparison_df["가장 최근 집계 기간"] = (
        comparison_df["집계 기간"]
    )


if comparison_df.empty:

    st.warning(
        "두 지표를 비교할 수 있는 영화 데이터가 없습니다."
    )

else:

    # 누적 관객 수가 가장 많은 영화
    audience_leader = comparison_df.sort_values(
        by=["누적 관객 수", "영화 이름"],
        ascending=[False, True]
    ).iloc[0]

    # 최장 연속 1위 기간이 가장 긴 영화
    streak_leader = comparison_df.sort_values(
        by=[
            "가장 긴 연속 1위 기간",
            "전체 1위 횟수",
            "영화 이름"
        ],
        ascending=[False, False, True]
    ).iloc[0]

    audience_leader_code = audience_leader["영화 코드"]
    streak_leader_code = streak_leader["영화 코드"]

    if audience_leader_code == streak_leader_code:

        st.info(
            "두 기준에서 선정된 영화는 같습니다. "
            f"{audience_leader['영화 이름']}이 "
            "누적 관객 수와 최장 연속 1위 기간 모두에서 "
            "가장 높은 기록을 보였습니다."
        )

    else:

        st.info(
            "두 기준에서 선정된 영화는 다릅니다. "
            f"누적 관객 수가 가장 많은 영화는 "
            f"{audience_leader['영화 이름']}이며, "
            f"최장 연속 1위 기간이 가장 긴 영화는 "
            f"{streak_leader['영화 이름']}입니다."
        )

    # 강조할 영화 구분
    def get_highlight_category(row):

        is_audience_leader = (
            row["영화 코드"] == audience_leader_code
        )

        is_streak_leader = (
            row["영화 코드"] == streak_leader_code
        )

        if is_audience_leader and is_streak_leader:
            return "두 기준 모두 1위"

        if is_audience_leader:
            return "누적 관객 수 1위"

        if is_streak_leader:
            return "최장 연속 1위"

        return "기타 영화"

    comparison_df["강조 구분"] = comparison_df.apply(
        get_highlight_category,
        axis=1
    )

    # 전체 1위 횟수에 따라 점 크기 설정
    comparison_df["점 크기"] = (
        comparison_df["전체 1위 횟수"].clip(lower=1)
    )

    fig = px.scatter(
        comparison_df,
        x="누적 관객 수",
        y="가장 긴 연속 1위 기간",
        size="점 크기",
        color="강조 구분",
        hover_name="영화 이름",
        custom_data=[
            "영화 이름",
            "개봉일 표시",
            "가장 최근 집계 기간",
            "누적 관객 수",
            "전체 1위 횟수",
            "가장 긴 연속 1위 기간"
        ],
        size_max=36,
        color_discrete_map={
            "두 기준 모두 1위": "#7B2CBF",
            "누적 관객 수 1위": "#E76F51",
            "최장 연속 1위": "#2A9D8F",
            "기타 영화": "#9AA0A6"
        },
        title=(
            "영화별 누적 관객 수와 최장 연속 1위 기간"
            f"<br><sup>실제 분석 기간: {analysis_period_text}"
            f" · 수집된 주 수: {len(periods)}주</sup>"
        )
    )

    fig.update_traces(
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "개봉일: %{customdata[1]}<br>"
            "가장 최근 집계 기간: %{customdata[2]}<br>"
            "누적 관객 수: %{customdata[3]:,}명<br>"
            "전체 1위 주 수: %{customdata[4]}주<br>"
            "최장 연속 1위 주 수: %{customdata[5]}주"
            "<extra></extra>"
        ),
        marker=dict(
            line=dict(
                width=1,
                color="white"
            ),
            opacity=0.85
        )
    )

    fig.update_layout(
        xaxis_title="가장 최근 누적 관객 수 (명)",
        yaxis_title="최장 연속 1위 주 수",
        height=700,
        legend_title_text="영화 구분",
        hoverlabel=dict(
            namelength=-1
        )
    )

    fig.update_xaxes(
        separatethousands=True
    )

    fig.update_yaxes(
        tickmode="linear",
        dtick=1
    )

    st.plotly_chart(
        fig,
        use_container_width=True
    )

    # 대표 영화 비교
    st.subheader("두 지표의 대표 영화")

    col1, col2 = st.columns(2)

    with col1:

        st.metric(
            "누적 관객 수 1위",
            audience_leader["영화 이름"],
            f"{audience_leader['누적 관객 수']:,}명"
        )

        st.caption(
            "개봉일: "
            + audience_leader["개봉일 표시"]
        )

    with col2:

        st.metric(
            "최장 연속 1위 기간 1위",
            streak_leader["영화 이름"],
            f"{streak_leader['가장 긴 연속 1위 기간']}주"
        )

        st.caption(
            "전체 1위 횟수: "
            + str(streak_leader["전체 1위 횟수"])
            + "주"
        )

    # 통합 비교표
    st.subheader("영화별 통합 비교표")

    comparison_table = comparison_df.sort_values(
        by="누적 관객 수",
        ascending=False
    ).copy()

    comparison_table.insert(
        0,
        "누적 관객 수 순위",
        range(1, len(comparison_table) + 1)
    )

    comparison_table["개봉일"] = (
        comparison_table["개봉일"].apply(format_date)
    )

    st.dataframe(
        comparison_table[
            [
                "누적 관객 수 순위",
                "영화 이름",
                "개봉일",
                "가장 최근 집계 기간",
                "누적 관객 수",
                "전체 1위 횟수",
                "가장 긴 연속 1위 기간",
                "강조 구분"
            ]
        ].rename(
            columns={
                "전체 1위 횟수": "전체 1위 주 수",
                "가장 긴 연속 1위 기간": "최장 연속 1위 주 수"
            }
        ),
        use_container_width=True,
        hide_index=True
    )


# ==================================================
# 21. 안내
# ==================================================

st.divider()

st.caption(
    "분석 결과는 현재 세션에서 수집한 데이터에 기반합니다. "
    "누적 관객 수는 영화별 가장 최근 집계 기간의 기록을 사용하며, "
    "여러 주의 누적 관객 수를 합산하지 않습니다. "
    "전체 1위 횟수는 수집된 집계 기간 중 1위를 차지한 횟수이며, "
    "최장 연속 1위 기간은 집계 기간이 7일 간격으로 이어지는 경우에만 "
    "연속으로 계산합니다."
)
