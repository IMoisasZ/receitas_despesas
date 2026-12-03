import io
import sqlite3
import numpy as np
import pandas as pd
import streamlit as st
import database as db
from theme import COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL
from ui_components import (
    aplicar_cores_excel,
    colorir_valores_styler,
    ordenar_creditos_no_final,
    seletor_escopo_empresa,
)


def _limpar_campo(val: object) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = " ".join(str(val).strip().split())
    if s.lower() in ("", "nan", "none", "null", "-"):
        return ""
    return s.upper()


def _formatar_cod_numerico(val: object) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    try:
        f = float(val)
        if f.is_integer():
            return str(int(f))
    except Exception:
        pass
    return _limpar_campo(val)


def enriquecer_lancamentos_com_dept_site(
    df_lancamentos: pd.DataFrame,
    db_path: str | None = None,
) -> pd.DataFrame:
    """
    Adiciona a coluna `dept_site` aos lançamentos:
    - Usa `departamento` sempre que preenchido;
    - Usa `site` APENAS quando `departamento` estiver vazio;
    - Marca `SEM DEPARTAMENTO / SITE` quando ambos estiverem vazios.
    """
    df = df_lancamentos.copy()
    if df.empty:
        df["dept_site"] = pd.Series(dtype="str")
        df["origem_dept_site"] = pd.Series(dtype="str")
        return df

    caminho_db = str(db_path or db.DB_PATH)
    with sqlite3.connect(caminho_db) as conn:
        tabelas = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='centros_custo'"
            ).fetchall()
        }
        if "centros_custo" not in tabelas:
            df["dept_site"] = "SEM CADASTRO DE CC"
            df["origem_dept_site"] = "SEM_CADASTRO"
            return df

        df_cc = pd.read_sql_query("SELECT * FROM centros_custo", conn)

    if df_cc.empty:
        df["dept_site"] = "SEM CADASTRO DE CC"
        df["origem_dept_site"] = "SEM_CADASTRO"
        return df

    # Prioriza ativo == 1 quando houver coluna ativo
    if "ativo" in df_cc.columns:
        ativos = df_cc[pd.to_numeric(df_cc["ativo"], errors="coerce").fillna(1) == 1]
        if not ativos.empty:
            df_cc = ativos.copy()

    mapa_emp_chave: dict[tuple[str, str], tuple[str, str]] = {}
    mapa_geral_chave: dict[str, tuple[str, str]] = {}

    for _, r in df_cc.iterrows():
        emp_k = _limpar_campo(r.get("empresa"))
        dept_val = _limpar_campo(r.get("departamento"))
        site_val = _limpar_campo(r.get("site"))

        if dept_val:
            area_final = dept_val
            origem_area = "DEPARTAMENTO"
        elif site_val:
            area_final = site_val
            origem_area = "SITE (FALLBACK)"
        else:
            area_final = "SEM DEPARTAMENTO / SITE"
            origem_area = "NENHUM"

        chaves = [
            _limpar_campo(r.get("sigla_cod_interno")),
            _limpar_campo(r.get("cod_interno")),
            _formatar_cod_numerico(r.get("cod_numerico")),
        ]
        for ch in chaves:
            if ch:
                mapa_emp_chave[(emp_k, ch)] = (area_final, origem_area)
                mapa_geral_chave.setdefault(ch, (area_final, origem_area))

    areas_res: list[str] = []
    origens_res: list[str] = []

    for _, row in df.iterrows():
        emp_l = _limpar_campo(row.get("empresa"))
        cc_l = _limpar_campo(row.get("centro_custo"))

        if not cc_l:
            areas_res.append("SEM CENTRO DE CUSTO")
            origens_res.append("SEM_CC")
            continue

        if (emp_l, cc_l) in mapa_emp_chave:
            a, o = mapa_emp_chave[(emp_l, cc_l)]
        elif cc_l in mapa_geral_chave:
            a, o = mapa_geral_chave[cc_l]
        else:
            a, o = f"CC NÃO CADASTRADO ({cc_l})", "NAO_CADASTRADO"

        areas_res.append(a)
        origens_res.append(o)

    df["dept_site"] = areas_res
    df["origem_dept_site"] = origens_res
    return df


def render_analises_departamento(
    df_todos: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str],
):
    """Renderiza análises financeiras consolidadas por Departamento (com fallback para Site)."""
    if qtd_pendentes_geral > 0:
        st.warning(
            f"Ainda existem **{qtd_pendentes_geral} lançamentos sem categoria/subcategoria** na aba de ajustes. "
            "Conclua a classificação para liberar as análises por Departamento / Site."
        )
        return

    st.subheader("Análises por Departamento (com fallback para Site quando vazio)")
    st.caption(
        "Regra aplicada: utiliza **Departamento** sempre que preenchido e recorre a **Site** "
        "apenas quando **Departamento** estiver vazio."
    )

    meses_disp = sorted(df_todos["ano_mes"].dropna().unique().tolist())
    c1, c2, c3 = st.columns([2, 1.1, 1.1])
    with c1:
        df_escopo, mostrar_emp, sufixo_emp, titulo_escopo = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="analise_dept_site"
        )
    mes_ini = c2.selectbox("De (Ano/Mês):", meses_disp, index=0, key="dept_mes_ini")
    mes_fim = c3.selectbox("Até (Ano/Mês):", meses_disp, index=len(meses_disp) - 1, key="dept_mes_fim")

    df_filt = df_escopo[
        (df_escopo["ano_mes"] >= mes_ini) & (df_escopo["ano_mes"] <= mes_fim)
    ].copy()

    if df_filt.empty:
        st.info("Nenhum lançamento encontrado no período e escopo selecionados.")
        return

    df_area = enriquecer_lancamentos_com_dept_site(df_filt)
    df_area["saldo"] = pd.to_numeric(df_area["credito"], errors="coerce").fillna(0.0) - pd.to_numeric(
        df_area["debito"], errors="coerce"
    ).fillna(0.0)

    # Filtro opcional por Departamento / Site e por origem (Departamento vs Site)
    f_col1, f_col2 = st.columns([2.5, 1.5])
    lista_areas_disp = sorted(df_area["dept_site"].dropna().unique().tolist())
    areas_sel = f_col1.multiselect(
        "Filtrar Departamento / Site (vazio = todos):",
        options=lista_areas_disp,
        default=[],
        key="flt_mult_dept_site",
    )
    apenas_com_area = f_col2.checkbox(
        "Ocultar sem CC / não cadastrados",
        value=False,
        key="chk_ocultar_sem_cc_dept",
    )

    if areas_sel:
        df_area = df_area[df_area["dept_site"].isin(areas_sel)].copy()
    if apenas_com_area:
        df_area = df_area[
            ~df_area["dept_site"].str.startswith(("SEM ", "CC NÃO CADASTRADO"))
        ].copy()

    if df_area.empty:
        st.info("Nenhum registro corresponde aos filtros aplicados.")
        return

    total_deb = float(df_area["debito"].sum())
    total_cred = float(df_area["credito"].sum())
    saldo_total = total_cred - total_deb
    qtd_areas = int(df_area["dept_site"].nunique())
    qtd_fallback_site = int((df_area["origem_dept_site"] == "SITE (FALLBACK)").sum())

    # 1. KPIs principais
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Total Saídas (Débitos)", f"R$ {total_deb:,.2f}")
    k2.metric("Total Entradas (Créditos)", f"R$ {total_cred:,.2f}")
    k3.metric("Saldo Líquido", f"R$ {saldo_total:,.2f}")
    k4.metric("Áreas (Dept / Site)", f"{qtd_areas}")
    k5.metric("Lançamentos via Site", f"{qtd_fallback_site:,}".replace(",", "."))

    # 2. Tabela resumo por Departamento / Site (e Empresa se visão separada)
    st.markdown("### 1. Resumo Consolidado por Departamento / Site")
    grp_cols = ["empresa", "dept_site"] if mostrar_emp else ["dept_site"]

    resumo = (
        df_area.groupby(grp_cols, as_index=False)
        .agg(
            Qtd_Lancamentos=("id", "count"),
            Total_Debito=("debito", "sum"),
            Total_Credito=("credito", "sum"),
            Saldo_Liquido=("saldo", "sum"),
            Fonte_Predominante=("origem_dept_site", lambda s: s.mode().iloc[0] if not s.mode().empty else ""),
        )
    )
    resumo["% Saídas"] = np.where(total_deb > 0, (resumo["Total_Debito"] / total_deb) * 100.0, 0.0)
    resumo["% Entradas"] = np.where(total_cred > 0, (resumo["Total_Credito"] / total_cred) * 100.0, 0.0)
    resumo = resumo.sort_values("Total_Debito", ascending=False).reset_index(drop=True)

    resumo["% Saídas Acumulado"] = resumo["% Saídas"].cumsum()

    st.dataframe(
        resumo.rename(columns={"dept_site": "Departamento / Site"})
        .style.format({
            "Total_Debito": "R$ {:,.2f}",
            "Total_Credito": "R$ {:,.2f}",
            "Saldo_Liquido": "R$ {:,.2f}",
            "% Saídas": "{:.1f}%",
            "% Entradas": "{:.1f}%",
            "% Saídas Acumulado": "{:.1f}%",
        })
        .map(colorir_valores_styler, subset=["Total_Debito", "Total_Credito", "Saldo_Liquido"]),
        use_container_width=True,
        hide_index=True,
    )

    # 3. Gráficos comparativos: Saídas vs Entradas e Evolução Mensal
    st.divider()
    g1, g2 = st.columns(2)

    with g1:
        st.markdown("#### Top Áreas por Saídas (Débitos)")
        top_saidas = (
            df_area.groupby("dept_site")["debito"]
            .sum()
            .sort_values(ascending=False)
            .head(12)
            .sort_values(ascending=True)
        )
        st.bar_chart(top_saidas, horizontal=True, color=COR_LARANJA_PRINCIPAL)

    with g2:
        st.markdown("#### Evolução Mensal de Débitos por Área (Top 6)")
        top6_areas = (
            df_area.groupby("dept_site")["debito"]
            .sum()
            .sort_values(ascending=False)
            .head(6)
            .index.tolist()
        )
        piv_mensal_top6 = (
            df_area[df_area["dept_site"].isin(top6_areas)]
            .pivot_table(
                values="debito",
                index="ano_mes",
                columns="dept_site",
                aggfunc="sum",
                fill_value=0.0,
            )
        )
        st.line_chart(piv_mensal_top6)

    # 4. Matriz Mensal por Departamento / Site
    st.divider()
    st.markdown("### 2. Matriz Mensal (Ano/Mês) por Departamento / Site")
    metrica_matriz = st.radio(
        "Métrica da matriz mensal:",
        ["Débitos (Saídas)", "Créditos (Entradas)", "Saldo Líquido (Crédito - Débito)"],
        horizontal=True,
        key="radio_metrica_dept_matriz",
    )
    col_val_mat = (
        "debito"
        if metrica_matriz == "Débitos (Saídas)"
        else ("credito" if metrica_matriz == "Créditos (Entradas)" else "saldo")
    )
    idx_mat = ["empresa", "dept_site"] if mostrar_emp else ["dept_site"]
    piv_mat = pd.pivot_table(
        df_area,
        values=col_val_mat,
        index=idx_mat,
        columns="ano_mes",
        aggfunc="sum",
        fill_value=0.0,
        margins=True,
        margins_name="TOTAL GERAL",
    )
    piv_mat = ordenar_creditos_no_final(piv_mat, df_area)

    st.dataframe(
        piv_mat.style.format("R$ {:,.2f}").map(colorir_valores_styler),
        use_container_width=True,
        height=420,
    )

    # 5. Drill-down: Centros de Custo e Categorias dentro de uma área selecionada
    st.divider()
    st.markdown("### 3. Detalhamento por Centro de Custo e Categoria dentro da Área")
    area_det = st.selectbox(
        "Selecione um Departamento / Site para detalhar:",
        options=sorted(df_area["dept_site"].unique().tolist()),
        key="sel_area_drilldown",
    )
    df_det = df_area[df_area["dept_site"] == area_det].copy()

    det_cc = (
        df_det.groupby(["empresa", "centro_custo", "categoria", "subcategoria"], as_index=False, dropna=False)
        .agg(
            Qtd=("id", "count"),
            Total_Debito=("debito", "sum"),
            Total_Credito=("credito", "sum"),
            Saldo_Liquido=("saldo", "sum"),
        )
        .sort_values("Total_Debito", ascending=False)
    )
    st.dataframe(
        det_cc.style.format({
            "Total_Debito": "R$ {:,.2f}",
            "Total_Credito": "R$ {:,.2f}",
            "Saldo_Liquido": "R$ {:,.2f}",
        }).map(colorir_valores_styler, subset=["Total_Debito", "Total_Credito", "Saldo_Liquido"]),
        use_container_width=True,
        hide_index=True,
        height=340,
    )

    # Exportação Excel da análise
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        resumo.to_excel(writer, sheet_name="Resumo_Dept_Site", index=False)
        aplicar_cores_excel(writer, "Resumo_Dept_Site")

        piv_mat.to_excel(writer, sheet_name="Matriz_Mensal_Dept_Site")
        aplicar_cores_excel(writer, "Matriz_Mensal_Dept_Site")

        det_cc.to_excel(writer, sheet_name="Detalhe_CC_Categoria", index=False)
        aplicar_cores_excel(writer, "Detalhe_CC_Categoria")

    st.download_button(
        label=f"Exportar Análise Departamento/Site ({sufixo_emp}_{mes_ini}_a_{mes_fim}) em Excel (.xlsx)",
        data=buf.getvalue(),
        file_name=f"analise_dept_site_{sufixo_emp}_{mes_ini}_a_{mes_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key=f"btn_dl_dept_site_{sufixo_emp}_{mes_ini}_{mes_fim}",
    )