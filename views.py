import io
import streamlit as st
import pandas as pd
import numpy as np
import database as db
from forecaster import METODOS_DISPONIVEIS, executar_previsao
from theme import COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL
from ui_components import (
    aplicar_cores_excel,
    colorir_valores_styler,
    ordenar_creditos_no_final,
    renderizar_card_mensal,
    seletor_escopo_empresa,
)


def render_tab_ajustes(df_todos: pd.DataFrame, mask_pendentes_geral: pd.Series, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    if qtd_pendentes_geral == 0:
        st.success("Todos os lançamentos de todas as empresas possuem Categoria e Subcategoria preenchidas!")
        return

    st.error(
        f"Existem **{qtd_pendentes_geral} lançamentos** sem Categoria ou Subcategoria. "
        "Selecione apenas opções já cadastradas na base e clique em **Salvar Ajustes**."
    )

    emp_ajuste_opcoes = ["Todas as Empresas"] + todas_empresas_lista
    emp_ajuste_sel = st.selectbox("Filtrar pendências por Empresa:", emp_ajuste_opcoes, key="filtro_emp_ajuste")

    df_pendentes = df_todos[mask_pendentes_geral].copy()
    if emp_ajuste_sel != "Todas as Empresas":
        df_pendentes = df_pendentes[df_pendentes["empresa"] == emp_ajuste_sel].copy()

    df_validos = df_todos.loc[
        ~mask_pendentes_geral,
        ["categoria", "subcategoria"]
    ].drop_duplicates()

    mapa_cat_sub = (
        df_validos.groupby("categoria")["subcategoria"]
        .apply(lambda s: sorted(s.unique().tolist()))
        .to_dict()
    )

    categorias_cadastradas = sorted(mapa_cat_sub.keys())
    subcategorias_cadastradas = sorted(df_validos["subcategoria"].unique().tolist())

    with st.expander("Preenchimento rápido em lote (por Favorecido)", expanded=True):
        favs_pendentes = sorted(df_pendentes["favorecido"].dropna().unique().tolist())
        col_f1, col_f2, col_f3, col_f4 = st.columns([3, 2, 2, 1.5])

        fav_sel = col_f1.selectbox("Favorecido com pendência:", favs_pendentes)
        cat_lote = col_f2.selectbox(
            "Categoria (cadastradas):",
            [""] + categorias_cadastradas,
            key="cat_lote"
        )

        subs_filtradas = mapa_cat_sub.get(cat_lote, []) if cat_lote else []
        sub_lote = col_f3.selectbox(
            "Subcategoria (vinculada):",
            [""] + subs_filtradas,
            key="sub_lote",
            disabled=(not cat_lote)
        )

        if col_f4.button("Aplicar ao Favorecido", use_container_width=True):
            if cat_lote and sub_lote:
                alvo = df_pendentes[df_pendentes["favorecido"] == fav_sel].copy()
                alvo["categoria"] = cat_lote
                alvo["subcategoria"] = sub_lote
                db.atualizar_categorias_lote(alvo)
                st.success(f"{len(alvo)} registros de '{fav_sel}' atualizados!")
                st.rerun()
            else:
                st.warning("Selecione a Categoria e a Subcategoria.")

    st.subheader("Edição Individual na Grade")
    cols_edicao = [
        "id", "empresa", "data", "favorecido", "historico", "centro_custo",
        "debito", "credito", "categoria", "subcategoria"
    ]

    df_editado = st.data_editor(
        df_pendentes[cols_edicao],
        use_container_width=True,
        hide_index=True,
        disabled=["id", "empresa", "data", "favorecido", "historico", "centro_custo", "debito", "credito"],
        column_config={
            "id": st.column_config.NumberColumn("ID", width="small"),
            "empresa": st.column_config.TextColumn("Empresa", width="small"),
            "data": st.column_config.TextColumn("Data", width="small"),
            "favorecido": st.column_config.TextColumn("Favorecido"),
            "historico": st.column_config.TextColumn("Histórico"),
            "centro_custo": st.column_config.TextColumn("Centro Custo", width="small"),
            "debito": st.column_config.NumberColumn("Débito (R$)", format="%.2f"),
            "credito": st.column_config.NumberColumn("Crédito (R$)", format="%.2f"),
            "categoria": st.column_config.SelectboxColumn(
                "Categoria",
                options=categorias_cadastradas,
                required=True
            ),
            "subcategoria": st.column_config.SelectboxColumn(
                "Subcategoria",
                options=subcategorias_cadastradas,
                required=True
            ),
        },
        key="editor_pendentes"
    )

    if st.button("Salvar Ajustes no Banco de Dados", type="primary"):
        pares_validos_set = set(zip(df_validos["categoria"], df_validos["subcategoria"]))
        inconsistentes = []

        for _, row in df_editado.iterrows():
            cat = row["categoria"]
            sub = row["subcategoria"]
            if pd.notna(cat) and pd.notna(sub) and str(cat).strip() != "" and str(sub).strip() != "":
                if (cat, sub) not in pares_validos_set:
                    inconsistentes.append(f"ID {row['id']}: '{sub}' não pertence a '{cat}'")

        if inconsistentes:
            st.error("Combinação inválida detectada:\n- " + "\n- ".join(inconsistentes))
        else:
            db.atualizar_categorias_lote(df_editado)
            st.success("Alterações salvas com sucesso!")
            st.rerun()


def render_tab_cards(df_todos: pd.DataFrame, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 para liberar os cards mensais.")
        return

    st.subheader("Cards de Desempenho Mensal")

    meses_cards_disp = sorted(df_todos["ano_mes"].unique().tolist())
    cc1, cc2, cc3, cc4, cc5 = st.columns([2, 1.1, 1.1, 1.3, 1.0])
    with cc1:
        df_cards_escopo, mostrar_separado_card, _, titulo_cards = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="aba_cards"
        )
    card_ini = cc2.selectbox("De (Ano/Mês):", meses_cards_disp, index=0, key="card_ini")
    card_fim = cc3.selectbox("Até (Ano/Mês):", meses_cards_disp, index=len(meses_cards_disp) - 1, key="card_fim")
    modo_card = cc4.selectbox(
        "Exibição nos cards:",
        ["Tabela", "Gráfico de Barras", "Gráfico de Pizza"],
        key="modo_exib_card"
    )
    cols_por_linha = cc5.selectbox("Por linha:", [1, 2, 3], index=1 if mostrar_separado_card else 2)

    df_cards = df_cards_escopo[
        (df_cards_escopo["ano_mes"] >= card_ini) & (df_cards_escopo["ano_mes"] <= card_fim)
    ].copy()

    meses_no_filtro = sorted(df_cards["ano_mes"].unique().tolist())

    if not meses_no_filtro:
        st.info("Nenhum lançamento encontrado para o intervalo selecionado.")
        return

    st.caption(f"Exibindo {len(meses_no_filtro)} meses ({card_ini} a {card_fim}) — {titulo_cards}")

    blocos_cards = [
        (ym, df_cards[df_cards["ano_mes"] == ym], "📅", False)
        for ym in meses_no_filtro
    ]
    blocos_cards.append(
        (f"TOTAL DO PERÍODO ({card_ini} a {card_fim})", df_cards, "📊", True)
    )

    for idx_start in range(0, len(blocos_cards), cols_por_linha):
        cols_grid = st.columns(cols_por_linha)
        for offset, (titulo_bloco, df_bloco, icone_bloco, eh_total) in enumerate(
            blocos_cards[idx_start : idx_start + cols_por_linha]
        ):
            with cols_grid[offset]:
                renderizar_card_mensal(
                    df_bloco=df_bloco,
                    titulo=titulo_bloco,
                    mostrar_separado=mostrar_separado_card,
                    modo_exibicao=modo_card,
                    icone=icone_bloco,
                    destaque_total=eh_total
                )


def render_tab_empresas(df_todos: pd.DataFrame, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 antes de analisar por empresa.")
        return

    st.subheader("Comparativo e Desempenho por Empresa")

    meses_emp = sorted(df_todos["ano_mes"].unique().tolist())
    ce1, ce2, ce3 = st.columns([1.5, 1.5, 2])
    emp_ini = ce1.selectbox("De (Ano/Mês):", meses_emp, index=0, key="emp_ini")
    emp_fim = ce2.selectbox("Até (Ano/Mês):", meses_emp, index=len(meses_emp) - 1, key="emp_fim")
    with ce3:
        df_emp_escopo, mostrar_col_emp_tab2, _, _ = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="aba_empresas"
        )

    df_emp_filt = df_emp_escopo[
        (df_emp_escopo["ano_mes"] >= emp_ini) & (df_emp_escopo["ano_mes"] <= emp_fim)
    ].copy()
    df_emp_filt["saldo"] = df_emp_filt["credito"] - df_emp_filt["debito"]

    resumo_emp = (
        df_emp_filt.groupby("empresa")
        .agg(
            Qtd_Lancamentos=("id", "count"),
            Total_Credito=("credito", "sum"),
            Total_Debito=("debito", "sum"),
            Saldo_Liquido=("saldo", "sum"),
        )
        .reset_index()
    )
    tot_cred_grp = resumo_emp["Total_Credito"].sum()
    tot_deb_grp = resumo_emp["Total_Debito"].sum()

    resumo_emp["% Entradas Grupo"] = np.where(tot_cred_grp > 0, resumo_emp["Total_Credito"] / tot_cred_grp * 100, 0.0)
    resumo_emp["% Saídas Grupo"] = np.where(tot_deb_grp > 0, resumo_emp["Total_Debito"] / tot_deb_grp * 100, 0.0)
    resumo_emp["Margem (%)"] = np.where(
        resumo_emp["Total_Credito"] > 0,
        (resumo_emp["Saldo_Liquido"] / resumo_emp["Total_Credito"]) * 100,
        0.0
    )

    linha_tot_emp = pd.DataFrame([{
        "empresa": "TOTAL GRUPO",
        "Qtd_Lancamentos": resumo_emp["Qtd_Lancamentos"].sum(),
        "Total_Credito": tot_cred_grp,
        "Total_Debito": tot_deb_grp,
        "Saldo_Liquido": resumo_emp["Saldo_Liquido"].sum(),
        "% Entradas Grupo": 100.0 if tot_cred_grp > 0 else 0.0,
        "% Saídas Grupo": 100.0 if tot_deb_grp > 0 else 0.0,
        "Margem (%)": ((tot_cred_grp - tot_deb_grp) / tot_cred_grp * 100) if tot_cred_grp > 0 else 0.0
    }])
    resumo_emp_exib = pd.concat([resumo_emp, linha_tot_emp], ignore_index=True)

    st.dataframe(
        resumo_emp_exib.style.format({
            "Total_Credito": "R$ {:,.2f}",
            "Total_Debito": "R$ {:,.2f}",
            "Saldo_Liquido": "R$ {:,.2f}",
            "% Entradas Grupo": "{:.1f}%",
            "% Saídas Grupo": "{:.1f}%",
            "Margem (%)": "{:.1f}%"
        }).map(colorir_valores_styler, subset=["Total_Credito", "Total_Debito", "Saldo_Liquido"]),
        use_container_width=True,
        hide_index=True
    )

    st.divider()
    ge1, ge2 = st.columns(2)
    with ge1:
        st.markdown("#### Evolução do Saldo Líquido Mensal por Empresa")
        piv_saldo_emp = df_emp_filt.pivot_table(
            values="saldo", index="ano_mes", columns="empresa", aggfunc="sum", fill_value=0.0
        )
        st.line_chart(piv_saldo_emp, color=[COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL][: len(piv_saldo_emp.columns)])

    with ge2:
        st.markdown("#### Comparativo de Entradas vs. Saídas por Empresa")
        comp_bar = resumo_emp.set_index("empresa")[["Total_Credito", "Total_Debito"]].rename(
            columns={"Total_Credito": "Créditos", "Total_Debito": "Débitos"}
        )
        st.bar_chart(comp_bar, color=[COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL])

    st.markdown("#### Matriz Mensal por Categoria")
    idx_matriz_emp = ["empresa", "categoria"] if mostrar_col_emp_tab2 else ["categoria"]
    piv_emp_cat = pd.pivot_table(
        df_emp_filt,
        values="saldo",
        index=idx_matriz_emp,
        columns="ano_mes",
        aggfunc="sum",
        fill_value=0.0,
        margins=True,
        margins_name="TOTAL GERAL"
    )
    piv_emp_cat = ordenar_creditos_no_final(piv_emp_cat, df_emp_filt)
    st.dataframe(
        piv_emp_cat.style.format("R$ {:,.2f}").map(colorir_valores_styler),
        use_container_width=True,
        height=420
    )


def render_tab_resumo(df_todos: pd.DataFrame, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 para liberar o painel executivo.")
        return

    col_m1, col_m2, col_m3 = st.columns([1.2, 1.2, 2])
    meses_disp = sorted(df_todos["ano_mes"].unique().tolist())
    mes_ini_res = col_m1.selectbox("De (Ano/Mês):", meses_disp, index=0, key="res_ini")
    mes_fim_res = col_m2.selectbox("Até (Ano/Mês):", meses_disp, index=len(meses_disp) - 1, key="res_fim")
    with col_m3:
        df_res_escopo, mostrar_col_emp_res, _, titulo_escopo_res = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="aba_resumo"
        )

    st.subheader(f"Painel Executivo — {titulo_escopo_res}")

    df_kpi = df_res_escopo[
        (df_res_escopo["ano_mes"] >= mes_ini_res) & (df_res_escopo["ano_mes"] <= mes_fim_res)
    ].copy()
    df_kpi["saldo"] = df_kpi["credito"] - df_kpi["debito"]

    total_entradas = df_kpi["credito"].sum()
    total_saidas = df_kpi["debito"].sum()
    saldo_liquido = total_entradas - total_saidas
    qtd_meses = max(df_kpi["ano_mes"].nunique(), 1)
    media_mensal_entradas = total_entradas / qtd_meses
    media_mensal_saidas = total_saidas / qtd_meses
    margem_caixa = (saldo_liquido / total_entradas * 100) if total_entradas > 0 else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Créditos (Entradas)", f"R$ {total_entradas:,.2f}")
    k2.metric("Total Débitos (Saídas)", f"R$ {total_saidas:,.2f}")
    k3.metric(
        "Saldo Líquido do Período",
        f"R$ {saldo_liquido:,.2f}",
        delta=f"{margem_caixa:.1f}% sobre entradas"
    )
    k4.metric("Qtd. Lançamentos", f"{len(df_kpi):,}".replace(",", "."))

    m1, m2, m3 = st.columns(3)
    m1.metric("Média Mensal de Entradas", f"R$ {media_mensal_entradas:,.2f}")
    m2.metric("Média Mensal de Saídas", f"R$ {media_mensal_saidas:,.2f}")
    m3.metric("Resultado Médio Mensal", f"R$ {(saldo_liquido / qtd_meses):,.2f}")

    st.divider()

    g1, g2 = st.columns(2)
    with g1:
        st.markdown("#### Evolução Mensal: Créditos vs. Débitos")
        evolucao_mes = (
            df_kpi.groupby("ano_mes")[["credito", "debito"]]
            .sum()
            .rename(columns={"credito": "Créditos (Entradas)", "debito": "Débitos (Saídas)"})
        )
        st.bar_chart(evolucao_mes, color=[COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL])

    with g2:
        st.markdown("#### Saldo Líquido Mensal (Crédito - Débito)")
        saldo_mes = (
            df_kpi.groupby("ano_mes")["saldo"]
            .sum()
            .rename("Saldo Líquido (R$)")
        )
        st.line_chart(saldo_mes, color=COR_AZUL_PRINCIPAL)

    g3, g4 = st.columns(2)
    with g3:
        st.markdown("#### Saídas por Categoria (Débitos)")
        saidas_cat = (
            df_kpi[df_kpi["debito"] > 0]
            .groupby("categoria")["debito"]
            .sum()
            .sort_values(ascending=True)
        )
        st.bar_chart(saidas_cat, horizontal=True, color=COR_LARANJA_PRINCIPAL)

    with g4:
        st.markdown("#### Entradas por Categoria (Créditos)")
        entradas_cat = (
            df_kpi[df_kpi["credito"] > 0]
            .groupby("categoria")["credito"]
            .sum()
            .sort_values(ascending=True)
        )
        st.bar_chart(entradas_cat, horizontal=True, color=COR_AZUL_PRINCIPAL)

    st.divider()
    st.markdown("#### Resumo Consolidado por Categoria")
    grp_resumo_cols = ["empresa", "categoria"] if mostrar_col_emp_res else ["categoria"]

    resumo_cat = (
        df_kpi.groupby(grp_resumo_cols)[["debito", "credito", "saldo"]]
        .sum()
        .rename(columns={"debito": "Total Débito", "credito": "Total Crédito", "saldo": "Saldo Líquido"})
    )
    resumo_cat["% Saídas"] = np.where(
        total_saidas > 0, (resumo_cat["Total Débito"] / total_saidas) * 100, 0.0
    )
    resumo_cat["% Entradas"] = np.where(
        total_entradas > 0, (resumo_cat["Total Crédito"] / total_entradas) * 100, 0.0
    )
    resumo_cat = ordenar_creditos_no_final(resumo_cat, df_kpi, col_cred="credito", col_deb="debito")

    if isinstance(resumo_cat.index, pd.MultiIndex):
        idx_tot = pd.MultiIndex.from_tuples([("TOTAL GERAL", "")], names=resumo_cat.index.names)
    else:
        idx_tot = ["TOTAL GERAL"]

    linha_total_cat = pd.DataFrame(
        [[total_saidas, total_entradas, saldo_liquido, 100.0, 100.0]],
        columns=resumo_cat.columns,
        index=idx_tot
    )
    resumo_cat_final = pd.concat([resumo_cat, linha_total_cat])

    st.dataframe(
        resumo_cat_final.style.format({
            "Total Débito": "R$ {:,.2f}",
            "Total Crédito": "R$ {:,.2f}",
            "Saldo Líquido": "R$ {:,.2f}",
            "% Saídas": "{:.1f}%",
            "% Entradas": "{:.1f}%",
        }).map(colorir_valores_styler, subset=["Total Débito", "Total Crédito", "Saldo Líquido"]),
        use_container_width=True
    )


def render_tab_relatorio(df_todos: pd.DataFrame, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    if qtd_pendentes_geral > 0:
        st.warning(
            f"Atenção: Ainda restam **{qtd_pendentes_geral} lançamentos sem classificação** na Aba 1. "
            "Resolva todas as pendências para liberar o relatório consolidado."
        )
        return

    st.subheader("Consolidado Realizado por Ano/Mês")

    meses_rel_disp = sorted(df_todos["ano_mes"].unique().tolist())
    col_r1, col_r2, col_r3 = st.columns([2, 1, 1])
    with col_r1:
        df_rel_escopo, mostrar_col_emp_rel, sufixo_rel_emp, _ = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="aba_relatorio"
        )
    rel_ini = col_r2.selectbox("Início Período:", meses_rel_disp, index=0, key="rel_ini")
    rel_fim = col_r3.selectbox("Fim Período:", meses_rel_disp, index=len(meses_rel_disp) - 1, key="rel_fim")

    visao = st.radio(
        "Exibir valores de:",
        [
            "Saldo Líquido (Crédito - Débito)",
            "Débito e Crédito (Lado a Lado)",
            "Apenas Débito",
            "Apenas Crédito"
        ],
        horizontal=True,
        key="visao_relatorio"
    )

    df_rel = df_rel_escopo[
        (df_rel_escopo["ano_mes"] >= rel_ini) & (df_rel_escopo["ano_mes"] <= rel_fim)
    ].copy()
    df_rel["saldo"] = df_rel["credito"] - df_rel["debito"]

    idx_detalhado = ["empresa", "categoria", "subcategoria"] if mostrar_col_emp_rel else ["categoria", "subcategoria"]
    idx_categoria = ["empresa", "categoria"] if mostrar_col_emp_rel else ["categoria"]

    if visao == "Apenas Débito":
        tabela = pd.pivot_table(
            df_rel, values="debito", index=idx_detalhado,
            columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
        )
    elif visao == "Apenas Crédito":
        tabela = pd.pivot_table(
            df_rel, values="credito", index=idx_detalhado,
            columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
        )
    elif visao == "Saldo Líquido (Crédito - Débito)":
        tabela = pd.pivot_table(
            df_rel, values="saldo", index=idx_detalhado,
            columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
        )
    else:
        tabela = (
            df_rel.groupby(idx_detalhado + ["ano_mes"])[["debito", "credito"]]
            .sum()
            .unstack(fill_value=0.0)
        )
        tabela = tabela.swaplevel(0, 1, axis=1).sort_index(axis=1, level=0)

    tabela = ordenar_creditos_no_final(tabela, df_rel)

    tabela_apenas_cat = pd.pivot_table(
        df_rel, values="saldo", index=idx_categoria,
        columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
    )
    tabela_apenas_cat = ordenar_creditos_no_final(tabela_apenas_cat, df_rel)

    st.dataframe(
        tabela.style.format("R$ {:,.2f}").map(colorir_valores_styler),
        use_container_width=True,
        height=540
    )

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        tabela.to_excel(writer, sheet_name="Detalhado_Subcategoria")
        aplicar_cores_excel(writer, "Detalhado_Subcategoria")

        tabela_apenas_cat.to_excel(writer, sheet_name="Resumo_Por_Categoria")
        aplicar_cores_excel(writer, "Resumo_Por_Categoria")

    st.download_button(
        label=f"Baixar Relatório Realizado ({rel_ini} a {rel_fim}) em Excel (.xlsx)",
        data=buffer.getvalue(),
        file_name=f"relatorio_realizado_{sufixo_rel_emp}_{rel_ini}_a_{rel_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


def render_tab_favorecido(df_todos: pd.DataFrame, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    """Aba 6: Análise unificada de Favorecidos (Fornecedores e Clientes)."""
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 para liberar a análise por favorecido.")
        return

    st.subheader("Análise por Favorecido (Fornecedores & Clientes)")

    col_fn0, col_fn1, col_fn2, col_fn3 = st.columns([2, 2.2, 1.5, 0.8])
    with col_fn0:
        df_fav_escopo, mostrar_col_emp_fav, _, _ = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="aba_favorecido"
        )
    tipo_mov_fav = col_fn1.radio(
        "Tipo de movimentação:",
        ["Fornecedores (Débitos)", "Clientes (Créditos)", "Todos (Saldo Líquido)"],
        horizontal=True
    )
    cats_filtro_fav = ["Todas"] + sorted(df_fav_escopo["categoria"].dropna().unique().tolist())
    cat_fav_sel = col_fn2.selectbox("Filtrar por Categoria:", cats_filtro_fav)
    top_n = col_fn3.number_input("Top:", min_value=5, max_value=100, value=15, step=5)

    df_fav = df_fav_escopo.copy()
    if cat_fav_sel != "Todas":
        df_fav = df_fav[df_fav["categoria"] == cat_fav_sel]

    if tipo_mov_fav == "Fornecedores (Débitos)":
        df_fav = df_fav[df_fav["debito"] > 0]
        col_metrica = "debito"
        cor_grafico = COR_LARANJA_PRINCIPAL
    elif tipo_mov_fav == "Clientes (Créditos)":
        df_fav = df_fav[df_fav["credito"] > 0]
        col_metrica = "credito"
        cor_grafico = COR_AZUL_PRINCIPAL
    else:
        df_fav["saldo"] = df_fav["credito"] - df_fav["debito"]
        col_metrica = "saldo"
        cor_grafico = COR_AZUL_PRINCIPAL

    grp_fav_cols = ["empresa", "favorecido"] if mostrar_col_emp_fav else ["favorecido"]

    ranking_fav = (
        df_fav.groupby(grp_fav_cols)
        .agg(
            Qtd_Lancamentos=("id", "count"),
            Total_Debito=("debito", "sum"),
            Total_Credito=("credito", "sum"),
            Ticket_Medio=(col_metrica, "mean"),
            Categoria_Principal=("categoria", lambda x: x.mode().iloc[0] if not x.mode().empty else "")
        )
        .reset_index()
    )
    ranking_fav["Saldo_Liquido"] = ranking_fav["Total_Credito"] - ranking_fav["Total_Debito"]

    if tipo_mov_fav == "Fornecedores (Débitos)":
        ranking_fav = ranking_fav.sort_values("Total_Debito", ascending=False)
        total_ref = ranking_fav["Total_Debito"].sum()
        ranking_fav["% Participação"] = np.where(total_ref > 0, ranking_fav["Total_Debito"] / total_ref * 100, 0.0)
    elif tipo_mov_fav == "Clientes (Créditos)":
        ranking_fav = ranking_fav.sort_values("Total_Credito", ascending=False)
        total_ref = ranking_fav["Total_Credito"].sum()
        ranking_fav["% Participação"] = np.where(total_ref > 0, ranking_fav["Total_Credito"] / total_ref * 100, 0.0)
    else:
        ranking_fav = ranking_fav.sort_values("Saldo_Liquido", ascending=True)
        ranking_fav["% Participação"] = 0.0

    ranking_fav["% Acumulado"] = ranking_fav["% Participação"].cumsum()

    col_fg1, col_fg2 = st.columns([1.2, 1.8])
    with col_fg1:
        st.markdown(f"#### Top {top_n} — {tipo_mov_fav}")
        top_df = ranking_fav.head(int(top_n)).copy()
        if mostrar_col_emp_fav:
            top_df["label_chart"] = top_df["empresa"] + " | " + top_df["favorecido"]
        else:
            top_df["label_chart"] = top_df["favorecido"]

        val_chart = "Total_Debito" if tipo_mov_fav == "Fornecedores (Débitos)" else (
            "Total_Credito" if tipo_mov_fav == "Clientes (Créditos)" else "Saldo_Liquido"
        )
        st.bar_chart(
            top_df.set_index("label_chart")[val_chart].sort_values(ascending=True),
            horizontal=True,
            color=cor_grafico
        )

    with col_fg2:
        st.markdown("#### Detalhamento por Favorecido")
        st.dataframe(
            ranking_fav.style.format({
                "Total_Debito": "R$ {:,.2f}",
                "Total_Credito": "R$ {:,.2f}",
                "Saldo_Liquido": "R$ {:,.2f}",
                "Ticket_Medio": "R$ {:,.2f}",
                "% Participação": "{:.1f}%",
                "% Acumulado": "{:.1f}%"
            }).map(colorir_valores_styler, subset=["Total_Debito", "Total_Credito", "Saldo_Liquido"]),
            use_container_width=True,
            hide_index=True,
            height=420
        )

    st.divider()
    st.markdown("#### Raio-X Individual do Favorecido (Fornecedor / Cliente)")
    lista_favs = sorted(ranking_fav["favorecido"].dropna().unique().tolist())
    if lista_favs:
        fav_detalhe = st.selectbox("Selecione um favorecido para ver a evolução mensal:", lista_favs)
        df_fav_indiv = df_fav_escopo[df_fav_escopo["favorecido"] == fav_detalhe].copy()

        c_fd1, c_fd2 = st.columns([1.5, 1.5])
        with c_fd1:
            evol_fav = df_fav_indiv.groupby("ano_mes")[["credito", "debito"]].sum()
            st.bar_chart(evol_fav, color=[COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL])
        with c_fd2:
            cols_raiox = ["empresa", "data", "historico", "centro_custo", "categoria", "subcategoria", "debito", "credito"]
            if not mostrar_col_emp_fav:
                cols_raiox.remove("empresa")
            st.dataframe(
                df_fav_indiv[cols_raiox]
                .style.format({"debito": "R$ {:,.2f}", "credito": "R$ {:,.2f}"})
                .map(colorir_valores_styler, subset=["debito", "credito"]),
                use_container_width=True,
                hide_index=True,
                height=300
            )


def render_tab_previsao(df_todos: pd.DataFrame, empresas_df: pd.DataFrame, qtd_pendentes_geral: int, todas_empresas_lista: list[str]):
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 antes de configurar as previsões.")
        return

    st.subheader("Configuração de Parâmetros e Janelas de Previsão")

    df_prev_escopo, mostrar_col_emp_prev, sufixo_prev_emp, _ = seletor_escopo_empresa(
        df_todos, todas_empresas_lista, key_prefix="aba_previsao"
    )
    empresas_no_escopo_prev = sorted(df_prev_escopo["empresa"].unique().tolist())
    meses_disponiveis = sorted(df_prev_escopo["ano_mes"].unique().tolist())

    col_p1, col_p2, col_p3, col_p4 = st.columns(4)
    hist_inicio = col_p1.selectbox("Início Base Histórica:", meses_disponiveis, index=0)
    hist_fim = col_p2.selectbox("Fim Base Histórica:", meses_disponiveis, index=len(meses_disponiveis) - 1)

    prev_inicio = col_p3.text_input("Início Previsão (AAAA-MM):", value="2026-11")
    prev_fim = col_p4.text_input("Fim Previsão (AAAA-MM):", value="2027-04")

    st.markdown("#### Método de Cálculo por Categoria / Subcategoria")

    lista_regras_empresas = []
    for emp_nome in empresas_no_escopo_prev:
        emp_id_loop = int(empresas_df.loc[empresas_df["nome"] == emp_nome, "id"].iloc[0])
        df_emp_sub = df_prev_escopo[df_prev_escopo["empresa"] == emp_nome]
        pares_emp = (
            df_emp_sub[["categoria", "subcategoria"]]
            .drop_duplicates()
            .sort_values(["categoria", "subcategoria"])
            .reset_index(drop=True)
        )
        cfg_emp = db.buscar_config_previsao(emp_id_loop)
        df_reg_emp = pares_emp.merge(cfg_emp, on=["categoria", "subcategoria"], how="left")
        df_reg_emp["empresa_id"] = emp_id_loop
        df_reg_emp["empresa"] = emp_nome
        df_reg_emp["metodo"] = df_reg_emp["metodo"].fillna("Média")
        df_reg_emp["fator_ajuste"] = df_reg_emp["fator_ajuste"].fillna(1.0)
        lista_regras_empresas.append(df_reg_emp)

    df_regras_todas = pd.concat(lista_regras_empresas, ignore_index=True)

    if mostrar_col_emp_prev:
        df_regras_ui = df_regras_todas[["empresa", "categoria", "subcategoria", "metodo", "fator_ajuste"]].copy()
        disabled_cols = ["empresa", "categoria", "subcategoria"]
    else:
        df_regras_ui = (
            df_regras_todas[["categoria", "subcategoria", "metodo", "fator_ajuste"]]
            .drop_duplicates(subset=["categoria", "subcategoria"])
            .sort_values(["categoria", "subcategoria"])
            .reset_index(drop=True)
        )
        disabled_cols = ["categoria", "subcategoria"]

    df_regras_edit = st.data_editor(
        df_regras_ui,
        use_container_width=True,
        hide_index=True,
        disabled=disabled_cols,
        column_config={
            "empresa": st.column_config.TextColumn("Empresa"),
            "categoria": st.column_config.TextColumn("Categoria"),
            "subcategoria": st.column_config.TextColumn("Subcategoria"),
            "metodo": st.column_config.SelectboxColumn(
                "Método de Cálculo",
                options=METODOS_DISPONIVEIS,
                required=True
            ),
            "fator_ajuste": st.column_config.NumberColumn(
                "Fator Multiplicador (ex: 1.05 = +5%)",
                min_value=0.0,
                max_value=10.0,
                step=0.01,
                format="%.2f"
            )
        },
        key=f"editor_regras_{sufixo_prev_emp}"
    )

    if st.button("Salvar Premissas e Calcular Previsão", type="primary"):
        if hist_inicio > hist_fim:
            st.error("O mês inicial da base histórica deve ser menor ou igual ao mês final.")
        elif prev_inicio > prev_fim:
            st.error("O mês inicial da previsão deve ser menor ou igual ao mês final.")
        else:
            resultados_empresas = []
            for emp_nome in empresas_no_escopo_prev:
                emp_id_loop = int(empresas_df.loc[empresas_df["nome"] == emp_nome, "id"].iloc[0])
                df_lanc_emp = df_prev_escopo[df_prev_escopo["empresa"] == emp_nome]

                if mostrar_col_emp_prev:
                    regras_emp_salvar = df_regras_edit[df_regras_edit["empresa"] == emp_nome][
                        ["categoria", "subcategoria", "metodo", "fator_ajuste"]
                    ].copy()
                else:
                    regras_emp_salvar = df_regras_edit.copy()

                db.salvar_config_previsao(emp_id_loop, regras_emp_salvar)
                df_prev_emp = executar_previsao(
                    df_lanc_emp, regras_emp_salvar, hist_inicio, hist_fim, prev_inicio, prev_fim
                )
                df_prev_emp["empresa"] = emp_nome
                resultados_empresas.append(df_prev_emp)

            st.session_state["df_previsao_atual"] = pd.concat(resultados_empresas, ignore_index=True)
            st.success("Previsão gerada com sucesso!")

    if "df_previsao_atual" not in st.session_state:
        return

    df_prev = st.session_state["df_previsao_atual"]

    if "empresa" not in df_prev.columns:
        del st.session_state["df_previsao_atual"]
        st.rerun()

    df_prev = df_prev[df_prev["empresa"].isin(empresas_no_escopo_prev)].copy()

    if df_prev.empty:
        st.info("Clique em **Salvar Premissas e Calcular Previsão** para gerar os números para esta seleção.")
        return

    st.divider()
    st.subheader("Resultado Projetado por Ano/Mês")

    visao_prev = st.radio(
        "Modo de visualização da previsão:",
        [
            "Saldo Líquido (Crédito - Débito)",
            "Débito e Crédito por Mês",
            "Apenas Débito (Saídas)",
            "Apenas Crédito (Entradas)"
        ],
        horizontal=True
    )

    idx_prev_det = (
        ["empresa", "categoria", "subcategoria", "metodo"]
        if mostrar_col_emp_prev
        else ["categoria", "subcategoria", "metodo"]
    )
    idx_prev_cat = ["empresa", "categoria"] if mostrar_col_emp_prev else ["categoria"]

    if visao_prev == "Saldo Líquido (Crédito - Débito)":
        pivot_prev = pd.pivot_table(
            df_prev,
            values="saldo_previsto",
            index=idx_prev_det,
            columns="ano_mes",
            aggfunc="sum",
            fill_value=0.0,
            margins=True,
            margins_name="TOTAL GERAL"
        )
    elif visao_prev == "Apenas Débito (Saídas)":
        pivot_prev = pd.pivot_table(
            df_prev[df_prev["debito_previsto"] > 0],
            values="debito_previsto",
            index=idx_prev_det,
            columns="ano_mes",
            aggfunc="sum",
            fill_value=0.0,
            margins=True,
            margins_name="TOTAL DÉBITOS"
        )
    elif visao_prev == "Apenas Crédito (Entradas)":
        pivot_prev = pd.pivot_table(
            df_prev[df_prev["credito_previsto"] > 0],
            values="credito_previsto",
            index=idx_prev_det,
            columns="ano_mes",
            aggfunc="sum",
            fill_value=0.0,
            margins=True,
            margins_name="TOTAL CRÉDITOS"
        )
    else:
        pivot_prev = (
            df_prev.groupby(idx_prev_det + ["ano_mes"])[["debito_previsto", "credito_previsto"]]
            .sum()
            .unstack(fill_value=0.0)
        )
        pivot_prev = pivot_prev.swaplevel(0, 1, axis=1).sort_index(axis=1, level=0)

    pivot_prev = ordenar_creditos_no_final(
        pivot_prev, df_prev, col_cred="credito_previsto", col_deb="debito_previsto"
    )

    pivot_prev_categoria = pd.pivot_table(
        df_prev,
        values="saldo_previsto",
        index=idx_prev_cat,
        columns="ano_mes",
        aggfunc="sum",
        fill_value=0.0,
        margins=True,
        margins_name="TOTAL GERAL"
    )
    pivot_prev_categoria = ordenar_creditos_no_final(
        pivot_prev_categoria, df_prev, col_cred="credito_previsto", col_deb="debito_previsto"
    )

    st.dataframe(
        pivot_prev.style.format("R$ {:,.2f}").map(colorir_valores_styler),
        use_container_width=True,
        height=500
    )

    buf_prev = io.BytesIO()
    with pd.ExcelWriter(buf_prev, engine="openpyxl") as writer:
        pivot_prev.to_excel(writer, sheet_name="Previsao_Subcategoria")
        aplicar_cores_excel(writer, "Previsao_Subcategoria")

        pivot_prev_categoria.to_excel(writer, sheet_name="Previsao_Por_Categoria")
        aplicar_cores_excel(writer, "Previsao_Por_Categoria")

        if mostrar_col_emp_prev:
            df_prev_export_det = df_prev[
                ["empresa", "categoria", "subcategoria", "metodo", "ano_mes", "debito_previsto", "credito_previsto", "saldo_previsto"]
            ].copy()
        else:
            df_prev_export_det = (
                df_prev.groupby(["categoria", "subcategoria", "metodo", "ano_mes"], as_index=False)[
                    ["debito_previsto", "credito_previsto", "saldo_previsto"]
                ]
                .sum()
            )

        df_prev_export_det.to_excel(writer, sheet_name="Base_Detalhada", index=False)
        aplicar_cores_excel(writer, "Base_Detalhada")

    st.download_button(
        label="Exportar Somente Previsão para Excel (.xlsx)",
        data=buf_prev.getvalue(),
        file_name=f"previsao_financeira_{sufixo_prev_emp}_{prev_inicio}_a_{prev_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    # Exportação Unificada: Realizado + Previsão
    st.divider()
    st.subheader("Exportação Unificada (Período Realizado + Período Previsto)")

    cu1, cu2, cu3 = st.columns([1.5, 1.5, 2])
    real_exp_ini = cu1.selectbox("Início do Realizado:", meses_disponiveis, index=0, key="unif_real_ini")
    real_exp_fim = cu2.selectbox("Fim do Realizado:", meses_disponiveis, index=len(meses_disponiveis) - 1, key="unif_real_fim")
    tipo_val_unif = cu3.selectbox(
        "Métrica nas colunas mensais:",
        ["Saldo Líquido (Crédito - Débito)", "Débito e Crédito (Lado a Lado)", "Apenas Débito", "Apenas Crédito"],
        key="unif_metrica"
    )

    df_real_unif = df_prev_escopo[
        (df_prev_escopo["ano_mes"] >= real_exp_ini) & (df_prev_escopo["ano_mes"] <= real_exp_fim)
    ].copy()
    df_real_unif["saldo"] = df_real_unif["credito"] - df_real_unif["debito"]
    df_real_unif["origem"] = "REALIZADO"
    df_real_unif = df_real_unif[["origem", "empresa", "categoria", "subcategoria", "ano_mes", "debito", "credito", "saldo"]]

    df_prev_unif = df_prev[~df_prev["ano_mes"].isin(df_real_unif["ano_mes"].unique())].copy()
    df_prev_unif = df_prev_unif.rename(
        columns={
            "debito_previsto": "debito",
            "credito_previsto": "credito",
            "saldo_previsto": "saldo"
        }
    )
    df_prev_unif["origem"] = "PREVISÃO"
    df_prev_unif = df_prev_unif[["origem", "empresa", "categoria", "subcategoria", "ano_mes", "debito", "credito", "saldo"]]

    df_completo = pd.concat([df_real_unif, df_prev_unif], ignore_index=True)

    idx_unif_sub = ["empresa", "categoria", "subcategoria"] if mostrar_col_emp_prev else ["categoria", "subcategoria"]
    idx_unif_cat = ["empresa", "categoria"] if mostrar_col_emp_prev else ["categoria"]

    if tipo_val_unif == "Apenas Débito":
        piv_unif_sub = pd.pivot_table(
            df_completo, values="debito", index=idx_unif_sub,
            columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
        )
    elif tipo_val_unif == "Apenas Crédito":
        piv_unif_sub = pd.pivot_table(
            df_completo, values="credito", index=idx_unif_sub,
            columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
        )
    elif tipo_val_unif == "Saldo Líquido (Crédito - Débito)":
        piv_unif_sub = pd.pivot_table(
            df_completo, values="saldo", index=idx_unif_sub,
            columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
        )
    else:
        piv_unif_sub = (
            df_completo.groupby(idx_unif_sub + ["ano_mes"])[["debito", "credito"]]
            .sum()
            .unstack(fill_value=0.0)
        )
        piv_unif_sub = piv_unif_sub.swaplevel(0, 1, axis=1).sort_index(axis=1, level=0)

    piv_unif_sub = ordenar_creditos_no_final(piv_unif_sub, df_completo)

    piv_unif_cat = pd.pivot_table(
        df_completo, values="saldo", index=idx_unif_cat,
        columns="ano_mes", aggfunc="sum", fill_value=0.0, margins=True, margins_name="TOTAL GERAL"
    )
    piv_unif_cat = ordenar_creditos_no_final(piv_unif_cat, df_completo)

    if mostrar_col_emp_prev:
        base_analitica_unif = (
            df_completo.groupby(
                ["origem", "empresa", "categoria", "subcategoria", "ano_mes"], as_index=False
            )[["debito", "credito", "saldo"]]
            .sum()
        )
    else:
        base_analitica_unif = (
            df_completo.groupby(
                ["origem", "categoria", "subcategoria", "ano_mes"], as_index=False
            )[["debito", "credito", "saldo"]]
            .sum()
        )

    buf_unif = io.BytesIO()
    with pd.ExcelWriter(buf_unif, engine="openpyxl") as writer:
        piv_unif_sub.to_excel(writer, sheet_name="Completo_Subcategoria")
        aplicar_cores_excel(writer, "Completo_Subcategoria")

        piv_unif_cat.to_excel(writer, sheet_name="Completo_Por_Categoria")
        aplicar_cores_excel(writer, "Completo_Por_Categoria")

        base_analitica_unif.to_excel(writer, sheet_name="Base_Unificada_Analitica", index=False)
        aplicar_cores_excel(writer, "Base_Unificada_Analitica")

    st.download_button(
        label=f"Baixar Excel Unificado: Realizado ({real_exp_ini} a {real_exp_fim}) + Previsão ({prev_inicio} a {prev_fim})",
        data=buf_unif.getvalue(),
        file_name=f"relatorio_completo_{sufixo_prev_emp}_{real_exp_ini}_a_{prev_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary"
    )