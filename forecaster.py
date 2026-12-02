import pandas as pd


METODOS_DISPONIVEIS = [
    "Média",
    "Mediana",
    "Último Mês",
    "Média Móvel (3M)",
    "Máximo",
    "Mínimo",
    "Zero (Não Recorrente)"
]


def gerar_lista_meses(inicio_ym: str, fim_ym: str) -> list[str]:
    periodos = pd.period_range(start=inicio_ym, end=fim_ym, freq="M")
    return [str(p) for p in periodos]


def calcular_estatistica(serie: pd.Series, metodo: str) -> float:
    if serie.empty or metodo == "Zero (Não Recorrente)":
        return 0.0
    if metodo == "Média":
        return float(serie.mean())
    if metodo == "Mediana":
        return float(serie.median())
    if metodo == "Último Mês":
        return float(serie.iloc[-1])
    if metodo == "Média Móvel (3M)":
        return float(serie.tail(3).mean())
    if metodo == "Máximo":
        return float(serie.max())
    if metodo == "Mínimo":
        return float(serie.min())
    return float(serie.mean())


def executar_previsao(
    df_lancamentos: pd.DataFrame,
    df_config: pd.DataFrame,
    hist_inicio: str,
    hist_fim: str,
    prev_inicio: str,
    prev_fim: str
) -> pd.DataFrame:
    meses_hist = gerar_lista_meses(hist_inicio, hist_fim)
    meses_prev = gerar_lista_meses(prev_inicio, prev_fim)

    df_hist = df_lancamentos[df_lancamentos["ano_mes"].isin(meses_hist)].copy()

    agrupado = (
        df_hist.groupby(["categoria", "subcategoria", "ano_mes"], as_index=False)[["debito", "credito"]]
        .sum()
    )

    resultados = []
    for _, cfg in df_config.iterrows():
        cat = cfg["categoria"]
        sub = cfg["subcategoria"]
        metodo = cfg["metodo"]
        fator = float(cfg.get("fator_ajuste", 1.0))

        sub_dados = agrupado[
            (agrupado["categoria"] == cat) & (agrupado["subcategoria"] == sub)
        ].set_index("ano_mes")

        serie_debito = sub_dados["debito"].reindex(meses_hist, fill_value=0.0)
        serie_credito = sub_dados["credito"].reindex(meses_hist, fill_value=0.0)

        deb_prev = calcular_estatistica(serie_debito, metodo) * fator
        cred_prev = calcular_estatistica(serie_credito, metodo) * fator

        for ym in meses_prev:
            resultados.append({
                "categoria": cat,
                "subcategoria": sub,
                "metodo": metodo,
                "ano_mes": ym,
                "debito_previsto": round(deb_prev, 2),
                "credito_previsto": round(cred_prev, 2),
                "saldo_previsto": round(cred_prev - deb_prev, 2),
            })

    return pd.DataFrame(resultados)