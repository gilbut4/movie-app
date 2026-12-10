
import streamlit as st
import requests
import pandas as pd
import plotly.express as px
import pytz

from datetime import datetime, timedelta, date

# ---------------------------------
# 기본 페이지 설정
# ---------------------------------

st.set_page_config(
    page_title="KOBIS 일별 박스오피스",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 KOBIS 일별 박스오피스")
st.caption("영화진흥위원회 공식 박스오피스 API를 활용한 일별 영화 순위 조회")

# ---------------------------------
# 한국 시간 기준 날짜
# ---------------------------------

KST = pytz.timezone("Asia/Seoul")

today_kst = datetime.now(KST).date()
yesterday = today_kst - timedelta(days=1)

# ---------------------------------
# API 인증키 확인
# ---------------------------------

try:
    API_KEY = st.secrets["KOBIS_KEY"]
except Exception:
    API_KEY = None

if not API_KEY:
    st.error(
        "KOBIS 인증키가 등록되지 않았습니다.\n\n"
        "Streamlit Cloud의 앱 관리 화면에서 "
        "Settings → Secrets로 이동한 다음 "
        "아래 내용을 등록해 주세요."
    )

    st.code('KOBIS_KEY = "발급받은_API_인증키"')
    st.info(
        "인증키는 영화진흥위원회 KOBIS 홈페이지에서 "
        "Open API를 신청하여 발급받을 수 있습니다."
    )
    st.stop()

# ---------------------------------
# 조회 조건
# ---------------------------------

st.subheader("📅 조회 조건")

selected_date = st.date_input(
    "조회 날짜",
    value=yesterday,
    min_value=date(2004, 1, 1),
    max_value=yesterday,
    format="YYYY-MM-DD"
)

# 공식 API 요청 주소
API_URL = (
    "https://www.kobis.or.kr/kobisopenapi/"
    "webservice/rest/boxoffice/searchDailyBoxOfficeList.json"
)

# ---------------------------------
# 데이터 조회 함수
# ---------------------------------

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
            raise ValueError(
                "API 응답에 박스오피스 정보가 없습니다."
            )

        result = data["boxOfficeResult"]

        movies = result.get("dailyBoxOfficeList", [])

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
            "인터넷 연결 또는 서버 상태를 확인해 주세요."
        )

    except ValueError as e:
        return None, [], (
            f"응답 데이터를 처리할 수 없습니다. {str(e)}"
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


# ---------------------------------
# 숫자 변환 함수
# ---------------------------------

def convert_number(value):

    try:
        if value is None or str(value).strip() == "":
            raise ValueError

        return int(value), True

    except (ValueError, TypeError, OverflowError):
        return 0, False


# ---------------------------------
# 조회 실행
# ---------------------------------

if st.button("🔍 박스오피스 조회", type="primary"):

    st.cache_data.clear()

    with st.spinner("박스오피스 데이터를 불러오는 중입니다..."):

        result, movies, error = get_boxoffice(selected_date)

    if error:
        st.error(error)

    else:

        # ---------------------------------
        # 응답 정보
        # ---------------------------------

        show_range = result.get("showRange", "")
        boxoffice_type = result.get("boxofficeType", "")

        st.success("박스오피스 정보를 성공적으로 불러왔습니다.")

        # ---------------------------------
        # 숫자 변환 및 데이터 정리
        # ---------------------------------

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
                "영화 이름": movie.get("movieNm", ""),
                "개봉일": movie.get("openDt", ""),
                "당일 관객 수": converted["audiCnt"],
                "누적 관객 수": converted["audiAcc"],
                "스크린 수": converted["scrnCnt"],
                "상영 횟수": converted["showCnt"]
            })

        df = pd.DataFrame(rows)

        # ---------------------------------
        # 조회 요약
        # ---------------------------------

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

        # ---------------------------------
        # 데이터가 없는 경우
        # ---------------------------------

        if df.empty:

            st.warning(
                "해당 날짜에 조회할 수 있는 박스오피스 영화가 없습니다."
            )

        else:

            # ---------------------------------
            # 영화 데이터 표
            # ---------------------------------

            st.subheader("🎥 영화별 박스오피스 정보")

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

            # ---------------------------------
            # 관객 수 가로 막대그래프
            # ---------------------------------

            st.subheader("📈 영화별 당일 관객 수")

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
                textposition="outside",
                hovertemplate=(
                    "<b>%{y}</b><br>"
                    "개봉일: %{customdata[0]}<br>"
                    "당일 관객 수: %{x:,}명<br>"
                    "누적 관객 수: %{customdata[2]:,}명"
                    "<extra></extra>"
                )
            )

            fig.update_layout(
                xaxis_title="당일 관객 수(명)",
                yaxis_title="",
                height=max(400, len(chart_df) * 55),
                showlegend=False
            )

            st.plotly_chart(
                fig,
                use_container_width=True
            )

            # ---------------------------------
            # CSV 다운로드
            # ---------------------------------

            st.subheader("💾 데이터 다운로드")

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

st.divider()

st.caption(
    "데이터 출처: 영화진흥위원회 영화관입장권통합전산망(KOBIS) "
    "| 일별 박스오피스 API"
)
