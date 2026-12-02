import pandas as pd


def processar_planilha_rateio(arquivo_excel) -> pd.DataFrame:
    # Localiza dinamicamente a linha de cabeçalho
    preview = pd.read_excel(arquivo_excel, header=None, nrows=10)
    header_idx = 0
    for idx, row in preview.iterrows():
        valores = [str(v).strip().lower() for v in row.values if pd.notna(v)]
        if "data" in valores and "categoria" in valores:
            header_idx = idx
            break

    arquivo_excel.seek(0)
    df = pd.read_excel(arquivo_excel, skiprows=header_idx)

    mapa_colunas = {
        "Data": "data",
        "Favorecido/Origem": "favorecido",
        "Histórico": "historico",
        "Centro de Custo": "centro_custo",
        "Categoria": "categoria",
        "Subcategoria": "subcategoria",
        "Débito": "debito",
        "Crédito": "credito",
    }
    df = df.rename(columns=mapa_colunas)

    # Remove linhas de rodapé ("Total", "Filtros:", etc.) ao validar a coluna Data
    df["data"] = pd.to_datetime(df["data"], errors="coerce", dayfirst=True)
    df = df.dropna(subset=["data"]).copy()

    df["ano"] = df["data"].dt.year
    df["mes"] = df["data"].dt.month
    df["ano_mes"] = df["data"].dt.strftime("%Y-%m")
    df["data"] = df["data"].dt.strftime("%Y-%m-%d")

    for col in ["favorecido", "historico", "centro_custo", "categoria", "subcategoria"]:
        df[col] = df[col].apply(
            lambda x: str(x).strip().upper() if pd.notna(x) and str(x).strip() != "" else None
        )

    for col in ["debito", "credito"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    return df