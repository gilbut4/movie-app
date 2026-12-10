
import streamlit as st
import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import pytz

from datetime import datetime, timedelta, date


# =========================================
# 1. 페이지 설정
# =========================================

st.set_page_config(
    page_title="KOBIS 일별 박스오피스",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 KOBIS 일별 박스오피스")
st.caption(
    "영화진흥위원회 공식 박스오피스 API를 활용한 영화 순위 및 점유율 분석"
)


# =========================================
# 2. 한국 시간 기준 날짜
# =========================================

KST = pytz.timezone("Asia/Seoul")

today_kst = datetime.now(KST).date()
yesterday = today_kst - timedelta(days=1)


# =========================================
# 3. API 인증키
# =========================================

try:
    API_KEY = st.secrets["KOBIS_KEY"]
except Exception:
    API_KEY = None

if not API_KEY:
    st.error(
        "KOBIS 인증키가 등록되지 않았습니다.\n\n"
        "Streamlit Cloud → Manage app → Settings → Secrets로 이동하여 "
        "다음 내용을 등록해 주세요."
    )

    st.code('KOBIS_KEY = "발급받은_API_인증키"')

    st.info(
        "인증키는 영화진흥위원회 KOBIS Open API에서 발급받을 수 있습니다."
    )

    st.stop()


# =========================================
# 4. API 주소
# =========================================

API_URL = (
    "https://www.kobis.or.kr/kobisopenapi/"
    "webservice/rest/boxoffice/searchDailyBoxOfficeList.json"
)


# =========================================
# 5. 조회 날짜
# =========================================

st.subheader("📅 조회 조건")

selected_date = st.date_input(
    "조회 날짜",
    value=yesterday,
    min_value=date(2004, 1, 1),
    max_value=yesterday,
    format="YYYY-MM-DD"
)


# =========================================
# 6. KOBIS 데이터 조회
# =========================================

@st.cache_data(ttl=300, show_spinner=False)
def get_boxoffice(target_date):

    params = {
        "key": API_KEY,
        "targetDt": target_date.strftime("%Y%m%d"),
        "itemPerPage": "10"
    }

    try:

        response = requests.get(
            API_URL,
            params=params,
            timeout=10
        )

        response.raise_for_status()

        data = response.json()

        if "boxOfficeResult" not in data:

            error_message = data.get(
                "faultInfo", {}
            ).get(
                "message",
                "박스오피스 응답을 확인할 수 없습니다."
            )

            raise ValueError(error_message)

        result = data["boxOfficeResult"]

        movies = result.get(
            "dailyBoxOfficeList",
            []
        )

        return result, movies, None

    except requests.exceptions.Timeout:

        return None, [], (
            "API 응답이 10초 이내에 도착하지 않았습니다. "
            "인터넷 연결이나 KOBIS 서버 상태를 확인해 주세요."
        )

    except requests.exceptions.HTTPError as e:

        return None, [], (
            f"HTTP 오류가 발생했습니다. "
            f"서버 응답 코드: {e.response.status_code}"
        )

    except requests.exceptions.ConnectionError:

        return None, [], (
            "KOBIS 서버에 연결할 수 없습니다. "
            "인터넷 연결을 확인해 주세요."
        )

    except ValueError as e:

        return None, [], (
            f"응답 데이터 처리 오류: {str(e)}"
        )

    except requests.exceptions.RequestException:

        return None, [], (
            "API 요청 중 오류가 발생했습니다. "
            "잠시 후 다시 시도해 주세요."
        )

    except Exception:

        return None, [], (
            "예상하지 못한 오류가 발생했습니다. "
            "인증키와 API 응답을 확인해 주세요."
        )


# =========================================
# 7. 숫자 변환
# =========================================

def convert_number(value):

    try:

        if value is None or str(value).strip() == "":
            raise ValueError

        return int(value), True

    except (ValueError, TypeError, OverflowError):

        return 0, False


# =========================================
# 8. 도넛 차트 생성 함수
# =========================================

def create_donut_chart(
    first_value,
    other_value,
    first_movie_name,
    total_value,
    percentage,
    title,
    unit
):

    labels = [
        "1위 영화",
        "나머지 9편"
    ]

    values = [
        first_value,
        other_value
    ]

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.65,
                sort=False,
                direction="clockwise",
                marker=dict(
                    line=dict(
                        color="white",
                        width=3
                    )
                ),
                textinfo="label+percent",
                textposition="outside",
                hovertemplate=(
                    "<b>%{label}</b><br>"
                    f"{unit}: %{{value:,}}<br>"
                    "상위 10편 전체 합계: "
                    f"{total_value:,}<br>"
                    f"점유율: %{{percent:.2%}}"
                    "<extra></extra>"
                )
            )
        ]
    )

    # 도넛 중앙에 1위 영화 점유율 표시
    fig.add_annotation(
        text=(
            f"<b>{percentage:.1f}%</b>"
            "<br><span style='font-size:12px'>"
            "1위 영화 비율"
            "</span>"
        ),
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(
            size=25
        )
    )

    fig.update_layout(
        title=dict(
            text=title,
            x=0.5,
            xanchor="center"
        ),
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=-0.2,
            xanchor="center",
            x=0.5
        ),
        margin=dict(
            t=80,
            b=70,
            l=30,
            r=30
        ),
        height=450
    )

    return fig


# =========================================
# 9. 조회 버튼
# =========================================

if st.button(
    "🔍 박스오피스 조회",
    type="primary"
):

    st.cache_data.clear()

    with st.spinner(
        "박스오피스 데이터를 불러오는 중입니다..."
    ):

        result, movies, error = get_boxoffice(
            selected_date
        )

    if error:

        st.error(error)

    else:

        # =================================
        # 10. 응답 정보
        # =================================

        show_range = result.get(
            "showRange",
            ""
        )

        boxoffice_type = result.get(
            "boxofficeType",
            ""
        )

        st.success(
            "박스오피스 정보를 성공적으로 불러왔습니다."
        )

        # =================================
        # 11. 숫자 변환 및 데이터 정리
        # =================================

        rows = []

        conversion_failures = 0

        numeric_fields = [
            "rank",
            "audiCnt",
            "audiAcc",
            "scrnCnt",
            "showCnt"
        ]

        for movie in movies:

            converted = {}

            for field in numeric_fields:

                number, success = convert_number(
                    movie.get(field)
                )

                converted[field] = number

                if not success:
                    conversion_failures += 1

            rows.append({

                "순위": converted["rank"],

                "영화 이름": movie.get(
                    "movieNm",
                    ""
                ),

                "개봉일": movie.get(
                    "openDt",
                    ""
                ),

                "당일 관객 수": converted["audiCnt"],

                "누적 관객 수": converted["audiAcc"],

                "스크린 수": converted["scrnCnt"],

                "상영 횟수": converted["showCnt"]

            })

        df = pd.DataFrame(rows)

        # =================================
        # 12. 조회 요약
        # =================================

        st.subheader("📊 조회 결과")

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "조회 기간",
            show_range if show_range else selected_date.strftime("%Y-%m-%d")
        )

        col2.metric(
            "불러온 영화 수",
            f"{len(df)}편"
        )

        col3.metric(
            "숫자 변환 실패",
            f"{conversion_failures}건"
        )

        st.caption(
            f"박스오피스 종류: {boxoffice_type} | "
            f"조회 요청일: {selected_date.strftime('%Y-%m-%d')}"
        )

        # =================================
        # 13. 데이터 없음
        # =================================

        if df.empty:

            st.warning(
                "해당 날짜에 조회할 수 있는 박스오피스 영화가 없습니다."
            )

        else:

            # =================================
            # 14. 영화 데이터 표
            # =================================

            st.subheader(
                "🎥 영화별 박스오피스 정보"
            )

            display_df = df.copy()

            for col in [
                "당일 관객 수",
                "누적 관객 수",
                "스크린 수",
                "상영 횟수"
            ]:

                display_df[col] = display_df[col].map(
                    lambda x: f"{x:,}"
                )

            st.dataframe(
                display_df,
                use_container_width=True,
                hide_index=True
            )

            # =================================
            # 15. 당일 관객 수 1위 영화
            # =================================

            st.divider()

            st.subheader(
                "🏆 당일 관객 수 1위 영화"
            )

            first_movie = df.loc[
                df["당일 관객 수"].idxmax()
            ]

            first_movie_name = first_movie["영화 이름"]

            first_audience = int(
                first_movie["당일 관객 수"]
            )

            first_show_count = int(
                first_movie["상영 횟수"]
            )

            audience_total = int(
                df["당일 관객 수"].sum()
            )

            show_total = int(
                df["상영 횟수"].sum()
            )

            audience_other = (
                audience_total - first_audience
            )

            show_other = (
                show_total - first_show_count
            )

            audience_percentage = (
                first_audience / audience_total * 100
                if audience_total > 0
                else 0
            )

            show_percentage = (
                first_show_count / show_total * 100
                if show_total > 0
                else 0
            )

            st.markdown(
                f"### 🥇 {first_movie_name}"
            )

            winner_col1, winner_col2, winner_col3 = st.columns(3)

            winner_col1.metric(
                "당일 관객 수",
                f"{first_audience:,}명"
            )

            winner_col2.metric(
                "누적 관객 수",
                f"{int(first_movie['누적 관객 수']):,}명"
            )

            winner_col3.metric(
                "상영 횟수",
                f"{first_show_count:,}회"
            )

            # =================================
            # 16. 도넛 차트 2개
            # =================================

            st.divider()

            st.subheader(
                "🍩 1위 영화 점유율 분석"
            )

            st.caption(
                "상위 10편의 전체 합계에서 1위 영화가 차지하는 비율을 비교합니다."
            )

            donut_col1, donut_col2 = st.columns(2)

            # 관객 수 도넛 차트

            with donut_col1:

                if audience_total > 0:

                    audience_fig = create_donut_chart(

                        first_value=first_audience,

                        other_value=audience_other,

                        first_movie_name=first_movie_name,

                        total_value=audience_total,

                        percentage=audience_percentage,

                        title=(
                            "상위 10편의 관객 중 "
                            "1위 영화의 비율"
                        ),

                        unit="관객 수"

                    )

                    st.plotly_chart(
                        audience_fig,
                        use_container_width=True
                    )

                else:

                    st.info(
                        "관객 수 합계가 0이므로 "
                        "관객 점유율을 계산할 수 없습니다."
                    )

            # 상영 횟수 도넛 차트

            with donut_col2:

                if show_total > 0:

                    show_fig = create_donut_chart(

                        first_value=first_show_count,

                        other_value=show_other,

                        first_movie_name=first_movie_name,

                        total_value=show_total,

                        percentage=show_percentage,

                        title=(
                            "상위 10편의 상영 횟수 중 "
                            "1위 영화의 비율"
                        ),

                        unit="상영 횟수"

                    )

                    st.plotly_chart(
                        show_fig,
                        use_container_width=True
                    )

                else:

                    st.info(
                        "상영 횟수 합계가 0이므로 "
                        "상영 점유율을 계산할 수 없습니다."
                    )

            # =================================
            # 17. 당일 관객 수 가로 막대그래프
            # =================================

            st.divider()

            st.subheader(
                "📈 영화별 당일 관객 수"
            )

            chart_df = df.sort_values(
                "당일 관객 수",
                ascending=True
            ).copy()

            chart_df["당일 관객 수 표시"] = (
                chart_df["당일 관객 수"].map(
                    lambda x: f"{x:,}명"
                )
            )

            fig = px.bar(

                chart_df,

                x="당일 관객 수",

                y="영화 이름",

                orientation="h",

                text="당일 관객 수 표시",

                hover_data={
                    "영화 이름": True,
                    "개봉일": True,
                    "당일 관객 수": ":,",
                    "누적 관객 수": ":,",
                    "당일 관객 수 표시": False
                },

                labels={
                    "당일 관객 수": "당일 관객 수(명)",
                    "영화 이름": "영화"
                },

                title="일별 영화 관객 수 비교"

            )

            fig.update_traces(
                textposition="outside"
            )

            fig.update_layout(
                xaxis_title="당일 관객 수(명)",
                yaxis_title="",
                height=max(
                    400,
                    len(chart_df) * 55
                ),
                showlegend=False
            )

            st.plotly_chart(
                fig,
                use_container_width=True
            )

            # =================================
            # 18. CSV 다운로드
            # =================================

            st.divider()

            st.subheader(
                "💾 데이터 다운로드"
            )

            csv = df.to_csv(
                index=False,
                encoding="utf-8-sig"
            )

            st.download_button(

                label="CSV 파일 다운로드",

                data=csv,

                file_name=(
                    f"KOBIS_boxoffice_"
                    f"{selected_date.strftime('%Y%m%d')}.csv"
                ),

                mime="text/csv"

            )


# =========================================
# 19. 하단 안내
# =========================================

st.divider()

st.caption(
    "데이터 출처: 영화진흥위원회 영화관입장권통합전산망(KOBIS) "
    "| 일별 박스오피스 API"
)
