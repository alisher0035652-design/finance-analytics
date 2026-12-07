import streamlit as st
import pandas as pd
import plotly.express as px
import os
import io
import json
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

st.set_page_config(page_title="Финансовая аналитика", layout="wide")

st.title("📊 Финансовая аналитика компании")
st.markdown("Интерактивный дашборд: **Cash-flow** и **Анализ Дт-Кт**.")


def normalize_name(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    return " ".join(str(val).strip().lower().split())


@st.cache_data(ttl=600)
def load_excel_bytes_from_drive():
    creds_dict = None
    if "GOOGLE_CREDENTIALS_JSON" in os.environ:
        creds_dict = json.loads(os.environ["GOOGLE_CREDENTIALS_JSON"])
    elif "gcp_service_account" in st.secrets:
        creds_dict = dict(st.secrets["gcp_service_account"])
    elif os.path.exists("credentials.json"):
        with open("credentials.json", "r", encoding="utf-8") as f:
            creds_dict = json.load(f)

    if not creds_dict:
        return None

    SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
    creds = service_account.Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    service = build("drive", "v3", credentials=creds)

    file_id = "1scLiIYRsJ7lPVPDfjxB2I-FQDHxxyJeo"

    try:
        request = service.files().get_media(fileId=file_id)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            status, done = downloader.next_chunk()
        fh.seek(0)
        return fh
    except Exception as e:
        st.error(f"Ошибка при скачивании файла: {e}")
        return None


def get_excluded_contragents(xls: pd.ExcelFile, sheet_names: list[str]) -> set[str]:
    excl_sheet = next(
        (s for s in sheet_names if "исключ" in s.lower() or "excl" in s.lower()),
        None,
    )
    if not excl_sheet:
        return set()

    excl_df = pd.read_excel(xls, sheet_name=excl_sheet, usecols=[0], header=None)
    if excl_df.empty:
        return set()

    col_a = excl_df.iloc[:, 0].dropna().tolist()
    excluded = set()
    for item in col_a:
        norm = normalize_name(item)
        # Пропускаем возможный заголовок столбца, если он так и называется
        if norm and norm not in {"контрагент", "поставщик", "исключение", "исключения"}:
            excluded.add(norm)
    return excluded


fh = load_excel_bytes_from_drive()

if fh:
    try:
        xls = pd.ExcelFile(fh)
        sheet_names = xls.sheet_names

        dt_kt_sheet = next(
            (s for s in sheet_names if "дт" in s.lower() or "кт" in s.lower() or "анализ" in s.lower()),
            sheet_names[0],
        )
        cash_sheet = next(
            (s for s in sheet_names if "cash" in s.lower() or "flow" in s.lower()),
            sheet_names[1] if len(sheet_names) > 1 else sheet_names[0],
        )

        excluded_contragents = get_excluded_contragents(xls, sheet_names)

        tabs = st.tabs(["📌 Анализ Дт-Кт", "💵 Cash-flow"])

        # --- Вкладка 1: Анализ Дт-Кт ---
        with tabs[0]:
            st.subheader("📋 Анализ Дт-Кт по контрагентам")

            main_df = pd.read_excel(xls, sheet_name=dt_kt_sheet, skiprows=8)
            main_df = main_df.dropna(how="all")

            valid_columns = [
                col for col in main_df.columns if str(col).strip() and not str(col).startswith("Unnamed")
            ]
            main_df = main_df[valid_columns]

            def format_number(val):
                try:
                    num = float(val)
                    return f"{num:,.2f}"
                except Exception:
                    return str(val)

            contragent_col = next(
                (col for col in main_df.columns if "КОНТРАГЕНТ" in str(col).upper()),
                main_df.columns[1] if len(main_df.columns) > 1 else None,
            )
            inn_col = next(
                (col for col in main_df.columns if "ИНН" in str(col).upper()),
                main_df.columns[0] if len(main_df.columns) > 0 else None,
            )
            saldo_col = next(
                (col for col in main_df.columns if "САЛЬДО" in str(col).upper()),
                "Сальдо" if "Сальдо" in main_df.columns else None,
            )

            col_filter1, col_filter2 = st.columns([1, 2])
            with col_filter1:
                hide_zero_saldo = st.checkbox("Скрыть с нулевым сальдо (0)", value=False)
            with col_filter2:
                apply_exclusions = st.checkbox(
                    f"Исключить поставщиков из листа «Исключения» ({len(excluded_contragents)})",
                    value=bool(excluded_contragents),
                )

            filtered_df = main_df.copy()

            if contragent_col and apply_exclusions and excluded_contragents:
                filtered_df = filtered_df[
                    ~filtered_df[contragent_col].apply(lambda x: normalize_name(x) in excluded_contragents)
                ]

            if saldo_col and hide_zero_saldo:
                saldo_num = pd.to_numeric(filtered_df[saldo_col], errors="coerce").fillna(0.0)
                filtered_df = filtered_df[saldo_num.abs() >= 1e-6]

            if contragent_col:
                unique_contragents = sorted(filtered_df[contragent_col].dropna().astype(str).unique().tolist())

                if unique_contragents:
                    selected_contragent = st.selectbox(
                        "🔍 Поиск и выбор контрагента:",
                        options=unique_contragents,
                    )

                    if selected_contragent:
                        matched_rows = filtered_df[filtered_df[contragent_col].astype(str) == selected_contragent]

                        if not matched_rows.empty:
                            row_data = matched_rows.iloc[0]

                            inn_val = row_data[inn_col] if inn_col in filtered_df.columns else "—"
                            postuplenie = format_number(row_data["Поступление"]) if "Поступление" in filtered_df.columns else "0.00"
                            spisanie = format_number(row_data["Списание"]) if "Списание" in filtered_df.columns else "0.00"
                            vkhodyashchie = format_number(row_data["Входящие"]) if "Входящие" in filtered_df.columns else "0.00"
                            iskhodyashchie = format_number(row_data["Исходящие"]) if "Исходящие" in filtered_df.columns else "0.00"
                            saldo = format_number(row_data[saldo_col]) if saldo_col in filtered_df.columns else "0.00"

                            st.markdown("### Сводка по контрагенту")

                            summary_df = pd.DataFrame({
                                "Показатель": ["ИНН", "Контрагент", "Поступление", "Списание", "Входящие", "Исходящие", "Сальдо"],
                                "Значение": [
                                    str(inn_val),
                                    str(selected_contragent),
                                    str(postuplenie),
                                    str(spisanie),
                                    str(vkhodyashchie),
                                    str(iskhodyashchie),
                                    str(saldo),
                                ],
                            })

                            st.table(summary_df)
                else:
                    st.info("После применения фильтров не осталось контрагентов.")

            st.markdown("---")
            st.markdown("### Общая таблица данных (срок/транзакции)")

            display_df = filtered_df.copy()
            for col in display_df.columns:
                if any(k in str(col).lower() for k in ["сумма", "поступление", "списание", "входящие", "исходящие", "сальдо"]):
                    display_df[col] = pd.to_numeric(display_df[col], errors="coerce").apply(
                        lambda x: f"{x:,.2f}" if pd.notnull(x) else ""
                    )

            st.dataframe(display_df, use_container_width=True)

        # --- Вкладка 2: Cash-flow ---
        with tabs[1]:
            st.subheader("💵 Cash-flow")
            cash_df = pd.read_excel(xls, sheet_name=cash_sheet)
            cash_df = cash_df.dropna(how="all")
            valid_cash_cols = [
                col for col in cash_df.columns if str(col).strip() and not str(col).startswith("Unnamed")
            ]
            cash_df = cash_df[valid_cash_cols]
            st.dataframe(cash_df, use_container_width=True)

    except Exception as e:
        st.error(f"Ошибка при обработке структуры Excel: {e}")
else:
    st.warning("⚠️ Не удалось загрузить файл с Google Диска.")
