import unicodedata
import pandas as pd


def _normalizar_nome_coluna(nome: object) -> str:
    if nome is None or (isinstance(nome, float) and pd.isna(nome)):
        return ""
    texto = str(nome).replace("_x000d_", " ").replace("_x000a_", " ")
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return " ".join(texto.strip().lower().split())


def processar_planilha_rateio(arquivo_excel) -> pd.DataFrame:
    if hasattr(arquivo_excel, "seek"):
        arquivo_excel.seek(0)

    # Localiza dinamicamente a linha de cabeçalho nas primeiras 25 linhas
    preview = pd.read_excel(arquivo_excel, header=None, nrows=25)
    header_idx = None
    for idx, row in preview.iterrows():
        valores = {_normalizar_nome_coluna(v) for v in row.values if pd.notna(v)}
        if "data" in valores and (
            "categoria" in valores or "cat." in valores or "categoria financeira" in valores
        ):
            header_idx = idx
            break

    if header_idx is None:
        raise ValueError(
            "Não foi possível localizar a linha de cabeçalho nas primeiras 25 linhas da planilha."
        )

    if hasattr(arquivo_excel, "seek"):
        arquivo_excel.seek(0)
    df = pd.read_excel(arquivo_excel, skiprows=header_idx)

    aliases_colunas = {
        "data": "data",
        "dt. movimento": "data",
        "dt movimento": "data",
        "data pagamento": "data",
        "favorecido/origem": "favorecido",
        "favorecido": "favorecido",
        "origem": "favorecido",
        "fornecedor/cliente": "favorecido",
        "historico": "historico",
        "descricao": "historico",
        "centro de custo": "centro_custo",
        "centro custo": "centro_custo",
        "c. custo": "centro_custo",
        "cc": "centro_custo",
        "categoria": "categoria",
        "cat": "categoria",
        "cat.": "categoria",
        "categoria financeira": "categoria",
        "grupo": "categoria",
        "subcategoria": "subcategoria",
        "sub-categoria": "subcategoria",
        "sub categoria": "subcategoria",
        "subgrupo": "subcategoria",
        "debito": "debito",
        "vl debito": "debito",
        "vl. debito": "debito",
        "valor debito": "debito",
        "credito": "credito",
        "vl credito": "credito",
        "vl. credito": "credito",
        "valor credito": "credito",
    }

    colunas_originais = list(df.columns)
    rename_map = {}
    destinos_usados = set()

    for col in colunas_originais:
        chave = _normalizar_nome_coluna(col)
        destino = aliases_colunas.get(chave)
        if destino and destino not in destinos_usados:
            rename_map[col] = destino
            destinos_usados.add(destino)

    df = df.rename(columns=rename_map)

    if "data" not in df.columns:
        raise ValueError(
            f"Coluna 'Data' não encontrada na planilha importada. Colunas lidas: {colunas_originais}"
        )

    # Remove linhas de rodapé ("Total", "Filtros:", etc.) ao validar a coluna Data
    df["data"] = pd.to_datetime(df["data"], errors="coerce", dayfirst=True)
    df = df.dropna(subset=["data"]).copy()

    df["ano"] = df["data"].dt.year
    df["mes"] = df["data"].dt.month
    df["ano_mes"] = df["data"].dt.strftime("%Y-%m")
    df["data"] = df["data"].dt.strftime("%Y-%m-%d")

    for col in ["favorecido", "historico", "centro_custo", "categoria", "subcategoria"]:
        if col not in df.columns:
            df[col] = None
        else:
            df[col] = df[col].apply(
                lambda x: " ".join(str(x).strip().upper().split())
                if pd.notna(x) and str(x).strip().lower() not in ("", "nan", "none", "null")
                else None
            )

    for col in ["debito", "credito"]:
        if col not in df.columns:
            df[col] = 0.0
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    if not df.empty and df["categoria"].isna().all() and df["subcategoria"].isna().all():
        raise ValueError(
            "Todas as linhas ficaram sem Categoria e Subcategoria após a leitura. "
            f"Verifique o layout da planilha. Colunas detectadas: {colunas_originais}"
        )

    cols_saida = [
        "data", "ano", "mes", "ano_mes",
        "favorecido", "historico", "centro_custo",
        "categoria", "subcategoria", "debito", "credito",
    ]
    return df[cols_saida].copy()