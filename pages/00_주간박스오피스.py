

import streamlit as st
import requests
import pandas as pd
import plotly.express as px

from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo


# =========================================
# 1. 페이지 설정
# =========================================

st.set_page_config(
    page_title="KOBIS 주간 박스오피스",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 KOBIS 주간 박스오피스")

st.caption(
    "영화진흥위원회 공식 API를 활용한 최근 52주 주간 박스오피스 분석"
)


# =========================================
# 2. 한국 시간 설정
# =========================================

KST = ZoneInfo("Asia/Seoul")

today_kst = datetime.now(KST).date()

default_date = today_kst - timedelta(days=1)


# =========================================
# 3. API 인증키
# =========================================

try:
    API_KEY = st.secrets["KOBIS_KEY"]
except Exception:
    API_KEY = None


if not API_KEY:

    st.error(
        "KOBIS 인증키가 등록되지 않았습니다."
    )

    st.markdown(
        """
        ### 인증키 등록 방법

        1. Streamlit Cloud에서 앱을 선택합니다.
        2. Manage app을 클릭합니다.
        3. Settings → Secrets로 이동합니다.
        4. 아래 내용을 입력하고 저장합니다.
        """
    )

    st.code(
        'KOBIS_KEY = "발급받은_API_인증키"',
        language="toml"
    )

    st.info(
        "인증키는 영화진흥위원회 KOBIS Open API에서 "
        "발급받을 수 있습니다."
    )

    st.stop()


# =========================================
# 4. API 설정
# =========================================

API_URL = (
    "https://www.kobis.or.kr/kobisopenapi/"
    "webservice/rest/boxoffice/searchWeeklyBoxOfficeList.json"
)

TOTAL_WEEKS = 52

TIMEOUT_SECONDS = 10


# =========================================
# 5. 숫자 변환 함수
# =========================================

def convert_number(value):

    try:

        if value is None or str(value).strip() == "":
            raise ValueError

        return int(value), True

    except (ValueError, TypeError, OverflowError):

        return None, False


# =========================================
# 6. 날짜 변환 함수
# =========================================

def convert_date(value):

    try:

        if value is None or str(value).strip() == "":
            raise ValueError

        converted = datetime.strptime(
            str(value).strip(),
            "%Y%m%d"
        ).date()

        return converted, True

    except (ValueError, TypeError, OverflowError):

        return None, False


# =========================================
# 7. 주간 박스오피스 API 호출
# =========================================

def request_weekly_boxoffice(target_date):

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
            timeout=TIMEOUT_SECONDS
        )

        response.raise_for_status()

        data = response.json()

        if "boxOfficeResult" not in data:

            return None, (
                "API 응답에 박스오피스 정보가 없습니다."
            )

        result = data["boxOfficeResult"]

        if not isinstance(result, dict):

            return None, (
                "API 응답 형식이 올바르지 않습니다."
            )

        if "weeklyBoxOfficeList" not in result:

            return None, (
                "주간 박스오피스 목록이 없습니다."
            )

        movies = result["weeklyBoxOfficeList"]

        if not isinstance(movies, list):

            return None, (
                "영화 목록 형식이 올바르지 않습니다."
            )

        show_range = result.get("showRange", "")

        year_week = result.get("yearWeekTime", "")

        if not show_range and not year_week:

            return None, (
                "집계 기간을 확인할 수 없습니다."
            )

        return {

            "showRange": show_range,

            "yearWeekTime": year_week,

            "movies": movies

        }, None

    except requests.exceptions.Timeout:

        return None, "응답 시간 초과"

    except requests.exceptions.HTTPError as e:

        return None, (
            f"HTTP 오류 ({e.response.status_code})"
        )

    except requests.exceptions.ConnectionError:

        return None, "서버 연결 실패"

    except requests.exceptions.JSONDecodeError:

        return None, "JSON 응답 해석 실패"

    except requests.exceptions.RequestException:

        return None, "API 요청 실패"

    except Exception:

        return None, "응답 데이터 처리 실패"


# =========================================
# 8. 영화 데이터 정리 함수
# =========================================

def process_movies(
    movies,
    show_range,
    year_week,
    target_date,
    period_key
):

    rows = []

    conversion_failures = 0

    for movie in movies:

        # 숫자 변환

        rank, rank_ok = convert_number(
            movie.get("rank")
        )

        audi_cnt, audi_ok = convert_number(
            movie.get("audiCnt")
        )

        audi_acc, acc_ok = convert_number(
            movie.get("audiAcc")
        )

        conversion_failures += sum([
            not rank_ok,
            not audi_ok,
            not acc_ok
        ])

        # 개봉일 변환

        open_date, date_ok = convert_date(
            movie.get("openDt")
        )

        if not date_ok:

            conversion_failures += 1

        # 영화 코드

        movie_code = str(
            movie.get("movieCd", "")
        ).strip()

        if not movie_code:

            conversion_failures += 1

        # 영화 이름

        movie_name = str(
            movie.get("movieNm", "")
        ).strip()

        rows.append({

            "집계 기간": show_range,

            "연도-주차": year_week,

            "집계 기간 키": period_key,

            "기준 날짜": target_date,

            "영화 코드": movie_code,

            "영화 이름": movie_name,

            "개봉일": open_date,

            "순위": rank,

            "주간 관객 수": audi_cnt,

            "누적 관객 수": audi_acc

        })

    return rows, conversion_failures


# =========================================
# 9. 상위 10편 분석 함수
# =========================================

def analyze_top_movies(df):

    if df.empty:

        return pd.DataFrame()

    # 영화 코드가 없는 데이터는 분석에서 제외

    analysis_df = df[
        df["영화 코드"].astype(str).str.strip() != ""
    ].copy()

    if analysis_df.empty:

        return pd.DataFrame()

    # 기준 날짜는 같은 요일 간격으로 조회되므로
    # 가장 큰 기준 날짜가 가장 최근 조회 주차를 나타냄

    analysis_df = analysis_df.sort_values(
        by=[
            "기준 날짜",
            "집계 기간 키"
        ],
        ascending=[
            False,
            False
        ]
    )

    # 영화별 순위표 등장 주 수 계산
    week_counts = (
        analysis_df.groupby("영화 코드")[
            "집계 기간 키"
        ].nunique()
    )

    # 영화별 가장 최근 기록 한 건만 선택
    latest_records = (
        analysis_df.drop_duplicates(
            subset=["영화 코드"],
            keep="first"
        ).copy()
    )

    # 가장 최근 기록에 등장한 누적 관객 수 사용
    latest_records["순위표 등장 주 수"] = (
        latest_records["영화 코드"].map(
            week_counts
        )
    )

    # 누적 관객 수가 숫자인 영화만 분석
    latest_records = latest_records[
        latest_records["누적 관객 수"].notna()
    ].copy()

    # 누적 관객 수 내림차순 정렬
    latest_records = latest_records.sort_values(
        by=[
            "누적 관객 수",
            "영화 이름"
        ],
        ascending=[
            False,
            True
        ]
    )

    # 상위 10편 추출
    top10 = latest_records.head(10).copy()

    return top10


# =========================================
# 10. 기준 날짜 선택
# =========================================

st.subheader("📅 조회 조건")

selected_date = st.date_input(
    "기준 날짜",
    value=default_date,
    min_value=date(2004, 1, 1),
    max_value=today_kst,
    format="YYYY-MM-DD"
)

st.info(
    "선택한 날짜부터 7일씩 거슬러 올라가며 "
    "서로 다른 집계 기간 52주를 조회합니다. "
    "weekGb=0을 사용하여 월요일부터 일요일까지의 "
    "주간 박스오피스 정보를 불러옵니다."
)


# =========================================
# 11. 세션 상태 초기화
# =========================================

if "weekly_rows" not in st.session_state:

    st.session_state.weekly_rows = []

if "weekly_stats" not in st.session_state:

    st.session_state.weekly_stats = {}

if "weekly_periods" not in st.session_state:

    st.session_state.weekly_periods = []

if "weekly_base_date" not in st.session_state:

    st.session_state.weekly_base_date = None

if "weekly_fetched_at" not in st.session_state:

    st.session_state.weekly_fetched_at = None


# =========================================
# 12. 조회 버튼
# =========================================

if st.button(
    "🔍 최근 52주 불러오기",
    type="primary",
    use_container_width=True
):

    # 기존 데이터 초기화

    st.session_state.weekly_rows = []

    st.session_state.weekly_stats = {}

    st.session_state.weekly_periods = []

    st.session_state.weekly_base_date = selected_date

    st.session_state.weekly_fetched_at = None

    all_rows = []

    requested_count = 0

    success_count = 0

    failure_count = 0

    duplicate_period_count = 0

    conversion_failures = 0

    successful_periods = []

    failed_periods = []

    seen_periods = set()

    # 진행률 표시

    progress_bar = st.progress(0)

    status_text = st.empty()

    status_detail = st.empty()

    # =====================================
    # 52주 반복 요청
    # =====================================

    for i in range(TOTAL_WEEKS):

        target_date = (
            selected_date - timedelta(days=7 * i)
        )

        requested_count += 1

        status_text.info(
            f"📡 {i + 1}/{TOTAL_WEEKS}주 조회 중..."
        )

        status_detail.caption(
            f"요청 기준 날짜: "
            f"{target_date.strftime('%Y-%m-%d')}"
        )

        data, error = request_weekly_boxoffice(
            target_date
        )

        if error:

            failure_count += 1

            failed_periods.append({

                "요청 기준 날짜": target_date,

                "실패 이유": error

            })

        else:

            success_count += 1

            show_range = data["showRange"]

            year_week = data["yearWeekTime"]

            movies = data["movies"]

            # 집계 기간 고유 키 생성

            period_key = (
                str(year_week).strip()
                if year_week
                else str(show_range).strip()
            )

            # 집계 기간 중복 검사

            if period_key in seen_periods:

                duplicate_period_count += 1

            else:

                seen_periods.add(period_key)

                successful_periods.append({

                    "연도-주차": year_week,

                    "집계 기간": show_range,

                    "요청 기준 날짜": target_date

                })

                rows, failed_conversions = process_movies(

                    movies=movies,

                    show_range=show_range,

                    year_week=year_week,

                    target_date=target_date,

                    period_key=period_key

                )

                all_rows.extend(rows)

                conversion_failures += failed_conversions

        progress_bar.progress(
            (i + 1) / TOTAL_WEEKS
        )

    # =====================================
    # 13. 데이터프레임 생성
    # =====================================

    df = pd.DataFrame(all_rows)

    duplicate_movie_count = 0

    if not df.empty:

        # 집계 기간 + 영화 코드 중복 확인

        duplicate_mask = df.duplicated(
            subset=[
                "집계 기간 키",
                "영화 코드"
            ],
            keep="first"
        )

        duplicate_movie_count = int(
            duplicate_mask.sum()
        )

        # 중복 데이터 제거

        df = df.drop_duplicates(
            subset=[
                "집계 기간 키",
                "영화 코드"
            ],
            keep="first"
        )

        df = df.sort_values(
            by=[
                "기준 날짜",
                "순위"
            ],
            ascending=[
                False,
                True
            ]
        ).reset_index(drop=True)

    # =====================================
    # 14. 데이터 수집 시각
    # =====================================

    fetched_at = datetime.now(KST)

    # =====================================
    # 15. 세션 상태 저장
    # =====================================

    st.session_state.weekly_rows = (
        df.to_dict("records")
        if not df.empty
        else []
    )

    st.session_state.weekly_periods = (
        successful_periods
    )

    st.session_state.weekly_fetched_at = (
        fetched_at
    )

    st.session_state.weekly_stats = {

        "requested": requested_count,

        "success": success_count,

        "failure": failure_count,

        "duplicate_periods": duplicate_period_count,

        "duplicate_movies": duplicate_movie_count,

        "conversion_failures": conversion_failures,

        "failed_periods": failed_periods

    }

    status_text.success(
        "52주 데이터 수집이 완료되었습니다."
    )

    status_detail.empty()


# =========================================
# 16. 조회 결과 출력
# =========================================

if st.session_state.weekly_base_date is not None:

    if st.session_state.weekly_base_date != selected_date:

        st.warning(
            "기준 날짜가 변경되었습니다. "
            "새 기준 날짜로 다시 조회해 주세요."
        )

    else:

        stats = st.session_state.weekly_stats

        rows = st.session_state.weekly_rows

        periods = st.session_state.weekly_periods

        fetched_at = st.session_state.weekly_fetched_at

        st.divider()

        # =================================
        # 17. 조회 요약
        # =================================

        st.subheader("📊 52주 조회 요약")

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "전체 요청 횟수",
            f"{stats.get('requested', 0)}회"
        )

        col2.metric(
            "성공 횟수",
            f"{stats.get('success', 0)}회"
        )

        col3.metric(
            "실패 횟수",
            f"{stats.get('failure', 0)}회"
        )

        col4, col5, col6 = st.columns(3)

        col4.metric(
            "중복 집계 기간",
            f"{stats.get('duplicate_periods', 0)}건"
        )

        col5.metric(
            "중복 영화 데이터",
            f"{stats.get('duplicate_movies', 0)}건"
        )

        col6.metric(
            "형식 변환 실패",
            f"{stats.get('conversion_failures', 0)}건"
        )

        # =================================
        # 18. 데이터 수집 시각
        # =================================

        if fetched_at:

            st.info(
                "🕒 데이터 수집 완료 시각: "
                + fetched_at.strftime(
                    "%Y년 %m월 %d일 %H시 %M분 %S초"
                )
                + " (한국 시간)"
            )

        st.caption(
            f"조회 기준 날짜: "
            f"{selected_date.strftime('%Y-%m-%d')}"
        )

        # =================================
        # 19. 실제 집계 기간
        # =================================

        st.divider()

        st.subheader(
            "🗓️ 실제로 불러온 집계 기간"
        )

        st.write(
            f"성공적으로 조회한 서로 다른 집계 기간: "
            f"**{len(periods)}주**"
        )

        if periods:

            period_df = pd.DataFrame(periods)

            st.dataframe(
                period_df[
                    [
                        "연도-주차",
                        "집계 기간",
                        "요청 기준 날짜"
                    ]
                ],
                use_container_width=True,
                hide_index=True
            )

        else:

            st.warning(
                "성공적으로 불러온 집계 기간이 없습니다."
            )

        # =================================
        # 20. 실패한 요청
        # =================================

        failed_periods = stats.get(
            "failed_periods",
            []
        )

        if failed_periods:

            with st.expander(
                f"⚠️ 실패한 요청 확인 "
                f"({len(failed_periods)}건)"
            ):

                failed_df = pd.DataFrame(
                    failed_periods
                )

                st.dataframe(
                    failed_df,
                    use_container_width=True,
                    hide_index=True
                )

                st.caption(
                    "실패한 주는 분석 데이터에 포함하지 않았습니다. "
                    "관객 수를 0으로 대체하지 않습니다."
                )

        # =================================
        # 21. 전체 주간 박스오피스 표
        # =================================

        st.divider()

        st.subheader(
            "🎥 최근 52주 주간 박스오피스 전체 데이터"
        )

        if rows:

            result_df = pd.DataFrame(rows)

            display_columns = [

                "집계 기간",

                "영화 코드",

                "영화 이름",

                "개봉일",

                "순위",

                "주간 관객 수",

                "누적 관객 수"

            ]

            display_df = result_df[
                display_columns
            ].copy()

            display_df["개봉일"] = (
                display_df["개봉일"].apply(
                    lambda x: (
                        x.strftime("%Y-%m-%d")
                        if isinstance(x, date)
                        else "변환 실패"
                    )
                )
            )

            for col in [
                "순위",
                "주간 관객 수",
                "누적 관객 수"
            ]:

                display_df[col] = (
                    display_df[col].apply(
                        lambda x: (
                            f"{x:,}"
                            if pd.notna(x)
                            else "변환 실패"
                        )
                    )
                )

            st.write(
                f"수집된 영화 기록: **{len(display_df):,}건**"
            )

            st.dataframe(
                display_df,
                use_container_width=True,
                hide_index=True,
                height=600
            )

        else:

            st.warning(
                "표시할 수 있는 주간 박스오피스 데이터가 없습니다."
            )

        # =================================
        # 22. 누적 관객 수 상위 10편 분석
        # =================================

        st.divider()

        st.header(
            "🏆 영화별 누적 관객 수 상위 10편"
        )

        st.markdown(
            """
            영화 코드를 기준으로 같은 영화를 구분한 뒤,
            영화별 가장 최근 집계 기간의 누적 관객 수를 사용합니다.

            여러 주의 누적 관객 수를 합산하지 않으며,
            순위표에 등장한 주 수는 별도로 계산합니다.
            """
        )

        if rows:

            analysis_df = pd.DataFrame(rows)

            top10_df = analyze_top_movies(
                analysis_df
            )

            if not top10_df.empty:

                # =================================
                # 23. 분석 기간 계산
                # =================================

                actual_periods = [
                    p["집계 기간"]
                    for p in periods
                    if p["집계 기간"]
                ]

                if actual_periods:

                    period_dates = []

                    for period in actual_periods:

                        try:

                            parts = period.split("~")

                            start_date = datetime.strptime(
                                parts[0].strip(),
                                "%Y-%m-%d"
                            ).date()

                            end_date = datetime.strptime(
                                parts[1].strip(),
                                "%Y-%m-%d"
                            ).date()

                            period_dates.append(
                                (start_date, end_date)
                            )

                        except (ValueError, IndexError):

                            continue

                    if period_dates:

                        analysis_start = min(
                            p[0] for p in period_dates
                        )

                        analysis_end = max(
                            p[1] for p in period_dates
                        )

                        analysis_period_text = (
                            f"{analysis_start:%Y-%m-%d} ~ "
                            f"{analysis_end:%Y-%m-%d}"
                        )

                    else:

                        analysis_period_text = (
                            "실제 집계 기간 확인 불가"
                        )

                else:

                    analysis_period_text = (
                        "실제 집계 기간 확인 불가"
                    )

                collected_weeks = len(periods)

                st.info(
                    f"📅 분석 기간: {analysis_period_text}\n\n"
                    f"📊 수집된 집계 기간: {collected_weeks}주\n\n"
                    f"🕒 분석 데이터 수집 시각: "
                    f"{fetched_at.strftime('%Y-%m-%d %H:%M:%S')} (한국 시간)"
                )

                # =================================
                # 24. 상위 10편 표
                # =================================

                st.subheader(
                    "누적 관객 수 상위 10편"
                )

                top_display = top10_df[

                    [
                        "영화 이름",
                        "개봉일",
                        "집계 기간",
                        "누적 관객 수",
                        "순위표 등장 주 수"
                    ]

                ].copy()

                top_display["개봉일"] = (
                    top_display["개봉일"].apply(
                        lambda x: (
                            x.strftime("%Y-%m-%d")
                            if isinstance(x, date)
                            else "변환 실패"
                        )
                    )
                )

                top_display["누적 관객 수"] = (
                    top_display["누적 관객 수"].apply(
                        lambda x: f"{x:,}명"
                    )
                )

                top_display["순위표 등장 주 수"] = (
                    top_display["순위표 등장 주 수"].apply(
                        lambda x: f"{x}주"
                    )
                )

                top_display.insert(
                    0,
                    "최종 순위",
                    range(1, len(top_display) + 1)
                )

                st.dataframe(
                    top_display,
                    use_container_width=True,
                    hide_index=True
                )

                # =================================
                # 25. Plotly 가로 막대그래프
                # =================================

                st.subheader(
                    "📈 누적 관객 수 상위 10편 비교"
                )

                chart_df = top10_df.copy()

                chart_df["개봉일 표시"] = (
                    chart_df["개봉일"].apply(
                        lambda x: (
                            x.strftime("%Y-%m-%d")
                            if isinstance(x, date)
                            else "변환 실패"
                        )
                    )
                )

                chart_df = chart_df.sort_values(
                    "누적 관객 수",
                    ascending=True
                )

                chart_df["관객 수 표시"] = (
                    chart_df["누적 관객 수"].apply(
                        lambda x: f"{x:,}명"
                    )
                )

                fig = px.bar(

                    chart_df,

                    x="누적 관객 수",

                    y="영화 이름",

                    orientation="h",

                    text="관객 수 표시",

                    hover_data={

                        "영화 이름": True,

                        "개봉일 표시": True,

                        "집계 기간": True,

                        "누적 관객 수": ":,",

                        "순위표 등장 주 수": True,

                        "관객 수 표시": False

                    },

                    labels={

                        "누적 관객 수": "누적 관객 수(명)",

                        "영화 이름": "영화",

                        "개봉일 표시": "개봉일",

                        "집계 기간": "가장 최근 집계 기간",

                        "순위표 등장 주 수": "순위표 등장 주 수"

                    },

                    title=(
                        "누적 관객 수 상위 10편"
                        f"<br><sup>분석 기간: "
                        f"{analysis_period_text} | "
                        f"수집된 주 수: {collected_weeks}주"
                        "</sup>"
                    )

                )

                fig.update_traces(
                    textposition="outside",
                    hovertemplate=(
                        "<b>%{y}</b><br>"
                        "개봉일: %{customdata[0]}<br>"
                        "가장 최근 집계 기간: %{customdata[1]}<br>"
                        "누적 관객 수: %{x:,}명<br>"
                        "순위표 등장 주 수: %{customdata[3]}주"
                        "<extra></extra>"
                    )
                )

                fig.update_layout(
                    xaxis_title="누적 관객 수(명)",
                    yaxis_title="",
                    height=max(
                        450,
                        len(chart_df) * 55
                    ),
                    showlegend=False
                )

                st.plotly_chart(
                    fig,
                    use_container_width=True
                )

                st.caption(
                    "※ 각 영화의 누적 관객 수는 가장 최근 집계 기간의 "
                    "기록 하나만 사용했습니다. "
                    "주별 누적 관객 수를 합산하지 않았습니다."
                )

            else:

                st.warning(
                    "영화 코드와 누적 관객 수가 유효한 "
                    "분석 대상 데이터가 없습니다."
                )

        else:

            st.warning(
                "분석할 주간 박스오피스 데이터가 없습니다."
            )

        # =================================
        # 26. 데이터 보존 안내
        # =================================

        st.divider()

        st.caption(
            "조회 데이터는 현재 Streamlit 세션의 "
            "session_state에만 저장됩니다. "
            "파일 다운로드나 업로드 기능은 제공하지 않습니다. "
            "새 세션이 시작되거나 세션이 종료되면 "
            "데이터가 유지되지 않을 수 있습니다."
        )


# =========================================
# 27. 하단 안내
# =========================================

st.divider()

st.caption(
    "데이터 출처: 영화진흥위원회 영화관입장권통합전산망(KOBIS) "
    "| 주간 박스오피스 API"
)
