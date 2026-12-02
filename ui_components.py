import math
import streamlit as st
import pandas as pd
import numpy as np
from openpyxl.styles import Font, PatternFill
from theme import COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL


def formatar_brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def colorir_valores_styler(val):
    if isinstance(val, (int, float, np.number)) and not pd.isna(val):
        if val < -0.004:
            return f"color: {COR_LARANJA_PRINCIPAL}; font-weight: 600;"
        elif val > 0.004:
            return f"color: {COR_AZUL_PRINCIPAL}; font-weight: 600;"
    return "opacity: 0.75;"


def seletor_escopo_empresa(df_todos: pd.DataFrame, empresas_lista: list[str], key_prefix: str):
    """
    Seletor padrão de escopo de empresa.
    Retorna: (df_filtrado, mostrar_coluna_empresa, sufixo_arquivo, titulo_escopo)
    """
    opcoes = [
        "Todas Separadas (com coluna Empresa)",
        "Todas Somadas (Consolidado)",
    ] + [f"Apenas: {emp}" for emp in empresas_lista]

    escolha = st.selectbox(
        "Visão por Empresa:",
        opcoes,
        key=f"escopo_emp_{key_prefix}"
    )

    if escolha == "Todas Separadas (com coluna Empresa)":
        return df_todos.copy(), True, "todas_separadas", "Todas as Empresas (Separadas)"
    elif escolha == "Todas Somadas (Consolidado)":
        return df_todos.copy(), False, "todas_somadas", "Todas as Empresas (Consolidado)"
    else:
        emp_escolhida = escolha.replace("Apenas: ", "", 1)
        df_filt = df_todos[df_todos["empresa"] == emp_escolhida].copy()
        return df_filt, False, emp_escolhida.lower(), emp_escolhida


def _gerar_svg_pizza(entradas: float, saidas: float, titulo_sub: str = "") -> str:
    """Gráfico de rosca em SVG puro usando Azul (#005CB9) para Entradas e Laranja (#F36F21) para Saídas."""
    v_ent = max(entradas, 0.0)
    v_sai = max(saidas, 0.0)
    total = v_ent + v_sai

    if total <= 0:
        return (
            f'<div style="text-align:center; padding:12px; font-size:0.8rem; opacity:0.7;">'
            f'{titulo_sub + ": " if titulo_sub else ""}Sem movimentação no período</div>'
        )

    pct_ent = (v_ent / total) * 100
    pct_sai = (v_sai / total) * 100

    cx, cy, r = 52, 52, 42
    if pct_ent >= 99.99:
        formas_svg = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{COR_AZUL_PRINCIPAL}" />'
    elif pct_sai >= 99.99:
        formas_svg = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{COR_LARANJA_PRINCIPAL}" />'
    else:
        ang_ent = (v_ent / total) * 2 * math.pi
        x1 = cx + r * math.sin(ang_ent)
        y1 = cy - r * math.cos(ang_ent)
        large_arc = 1 if ang_ent > math.pi else 0
        path_ent = (
            f'M {cx} {cy} L {cx} {cy - r} '
            f'A {r} {r} 0 {large_arc} 1 {x1:.2f} {y1:.2f} Z'
        )
        formas_svg = (
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{COR_LARANJA_PRINCIPAL}" />'
            f'<path d="{path_ent}" fill="{COR_AZUL_PRINCIPAL}" />'
        )

    cabecalho_sub = (
        f'<div style="font-size:0.78rem; font-weight:700; margin-bottom:4px;">{titulo_sub}</div>'
        if titulo_sub else ""
    )

    return (
        f'<div style="margin-top:8px;">'
        f'{cabecalho_sub}'
        f'<div style="display:flex; align-items:center; gap:14px; padding:6px 4px;">'
        f'<svg width="104" height="104" viewBox="0 0 104 104" style="flex-shrink:0;">'
        f'{formas_svg}'
        f'<circle cx="{cx}" cy="{cy}" r="18" fill="#FFFFFF" fill-opacity="0.92" />'
        f'</svg>'
        f'<div style="display:flex; flex-direction:column; gap:6px; font-size:0.8rem; width:100%;">'
        f'<div style="display:flex; align-items:center; justify-content:space-between;">'
        f'<span><span style="display:inline-block; width:10px; height:10px; background:{COR_AZUL_PRINCIPAL}; border-radius:2px; margin-right:6px;"></span>Entradas</span>'
        f'<strong style="color:{COR_AZUL_PRINCIPAL};">{pct_ent:.1f}%</strong>'
        f'</div>'
        f'<div style="display:flex; align-items:center; justify-content:space-between;">'
        f'<span><span style="display:inline-block; width:10px; height:10px; background:{COR_LARANJA_PRINCIPAL}; border-radius:2px; margin-right:6px;"></span>Saídas</span>'
        f'<strong style="color:{COR_LARANJA_PRINCIPAL};">{pct_sai:.1f}%</strong>'
        f'</div>'
        f'</div>'
        f'</div>'
        f'</div>'
    )


def _gerar_html_barras(entradas: float, saidas: float, titulo_sub: str = "") -> str:
    """Barras horizontais comparando Entradas (Azul) vs Saídas (Laranja)."""
    v_ent = max(entradas, 0.0)
    v_sai = max(saidas, 0.0)
    maior = max(v_ent, v_sai, 1.0)
    w_ent = (v_ent / maior) * 100
    w_sai = (v_sai / maior) * 100

    cabecalho_sub = (
        f'<div style="font-size:0.78rem; font-weight:700; margin-bottom:4px;">{titulo_sub}</div>'
        if titulo_sub else ""
    )

    return (
        f'<div style="margin-top:8px;">'
        f'{cabecalho_sub}'
        f'<div style="margin-bottom:6px;">'
        f'<div style="display:flex; justify-content:space-between; font-size:0.76rem; margin-bottom:2px;">'
        f'<span style="color:{COR_AZUL_PRINCIPAL}; font-weight:600;">Entradas</span>'
        f'<span style="color:{COR_AZUL_PRINCIPAL}; font-weight:600;">{formatar_brl(entradas)}</span>'
        f'</div>'
        f'<div style="width:100%; background:rgba(128,128,128,0.18); height:11px; border-radius:5px; overflow:hidden;">'
        f'<div style="width:{w_ent:.1f}%; background:{COR_AZUL_PRINCIPAL}; height:100%; border-radius:5px;"></div>'
        f'</div>'
        f'</div>'
        f'<div>'
        f'<div style="display:flex; justify-content:space-between; font-size:0.76rem; margin-bottom:2px;">'
        f'<span style="color:{COR_LARANJA_PRINCIPAL}; font-weight:600;">Saídas</span>'
        f'<span style="color:{COR_LARANJA_PRINCIPAL}; font-weight:600;">{formatar_brl(saidas)}</span>'
        f'</div>'
        f'<div style="width:100%; background:rgba(128,128,128,0.18); height:11px; border-radius:5px; overflow:hidden;">'
        f'<div style="width:{w_sai:.1f}%; background:{COR_LARANJA_PRINCIPAL}; height:100%; border-radius:5px;"></div>'
        f'</div>'
        f'</div>'
        f'</div>'
    )


def renderizar_card_mensal(
    df_bloco: pd.DataFrame,
    titulo: str,
    mostrar_separado: bool,
    modo_exibicao: str = "Tabela",
    icone: str = "📅",
    destaque_total: bool = False
):
    """Renderiza card mensal ou consolidado com cabeçalho fixo (Entradas, Saídas, Saldo) + Tabela/Gráfico."""
    entradas = float(df_bloco["credito"].sum())
    saidas = float(df_bloco["debito"].sum())
    saldo = entradas - saidas
    cor_saldo = COR_AZUL_PRINCIPAL if saldo >= 0 else COR_LARANJA_PRINCIPAL
    sinal_saldo = "+" if saldo > 0 else ""

    bg_bloco = "rgba(0, 92, 185, 0.10)" if destaque_total else "rgba(128, 128, 128, 0.08)"
    borda_bloco = f"border: 1px solid {COR_LARANJA_PRINCIPAL};" if destaque_total else "border: 1px solid rgba(128,128,128,0.2);"
    qtd_fmt = f"{len(df_bloco):,}".replace(",", ".")

    html_topo = (
        f'<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">'
        f'<span style="font-size:1.10rem; font-weight:700;">{icone} {titulo}</span>'
        f'<span style="font-size:0.80rem; opacity:0.75;">{qtd_fmt} lançamentos</span>'
        f'</div>'
        f'<div style="display:grid; grid-template-columns: repeat(3, 1fr); gap:8px; padding:8px; background:{bg_bloco}; {borda_bloco} border-radius:6px;">'
        f'<div><div style="font-size:0.74rem; opacity:0.8;">Entradas</div>'
        f'<div style="font-size:0.93rem; font-weight:700; color:{COR_AZUL_PRINCIPAL};">{formatar_brl(entradas)}</div></div>'
        f'<div><div style="font-size:0.74rem; opacity:0.8;">Saídas</div>'
        f'<div style="font-size:0.93rem; font-weight:700; color:{COR_LARANJA_PRINCIPAL};">{formatar_brl(saidas)}</div></div>'
        f'<div><div style="font-size:0.74rem; opacity:0.8;">Saldo</div>'
        f'<div style="font-size:0.93rem; font-weight:700; color:{cor_saldo};">{sinal_saldo}{formatar_brl(saldo)}</div></div>'
        f'</div>'
    )

    html_corpo = ""

    if modo_exibicao == "Tabela":
        if mostrar_separado:
            emps_no_bloco = sorted(df_bloco["empresa"].unique().tolist())
            linhas_tr = []
            for emp in emps_no_bloco:
                df_e = df_bloco[df_bloco["empresa"] == emp]
                e_cred = float(df_e["credito"].sum())
                e_deb = float(df_e["debito"].sum())
                e_sal = e_cred - e_deb
                e_cor = COR_AZUL_PRINCIPAL if e_sal >= 0 else COR_LARANJA_PRINCIPAL
                linhas_tr.append(
                    f'<tr style="border-bottom:1px solid rgba(128,128,128,0.18);">'
                    f'<td style="padding:4px 2px; font-weight:600; font-size:0.82rem;">{emp}</td>'
                    f'<td style="padding:4px 2px; text-align:right; color:{COR_AZUL_PRINCIPAL}; font-size:0.82rem;">{formatar_brl(e_cred)}</td>'
                    f'<td style="padding:4px 2px; text-align:right; color:{COR_LARANJA_PRINCIPAL}; font-size:0.82rem;">{formatar_brl(e_deb)}</td>'
                    f'<td style="padding:4px 2px; text-align:right; font-weight:600; color:{e_cor}; font-size:0.82rem;">{formatar_brl(e_sal)}</td>'
                    f'</tr>'
                )
            html_corpo = (
                f'<div style="margin-top:10px;">'
                f'<div style="font-size:0.75rem; font-weight:600; opacity:0.8; margin-bottom:4px;">Detalhamento por Empresa:</div>'
                f'<table style="width:100%; border-collapse:collapse;">'
                f'<thead><tr style="border-bottom:1px solid rgba(128,128,128,0.3); font-size:0.72rem; opacity:0.8;">'
                f'<th style="text-align:left; padding-bottom:3px;">Empresa</th>'
                f'<th style="text-align:right; padding-bottom:3px;">Entradas</th>'
                f'<th style="text-align:right; padding-bottom:3px;">Saídas</th>'
                f'<th style="text-align:right; padding-bottom:3px;">Saldo</th>'
                f'</tr></thead>'
                f'<tbody>{"".join(linhas_tr)}</tbody>'
                f'</table></div>'
            )

    elif modo_exibicao == "Gráfico de Barras":
        if mostrar_separado:
            emps_no_bloco = sorted(df_bloco["empresa"].unique().tolist())
            blocos_emp = []
            for emp in emps_no_bloco:
                df_e = df_bloco[df_bloco["empresa"] == emp]
                e_cred = float(df_e["credito"].sum())
                e_deb = float(df_e["debito"].sum())
                e_sal = e_cred - e_deb
                e_cor = COR_AZUL_PRINCIPAL if e_sal >= 0 else COR_LARANJA_PRINCIPAL
                sub_titulo = f'{emp} — Saldo: <span style="color:{e_cor};">{formatar_brl(e_sal)}</span>'
                blocos_emp.append(
                    f'<div style="padding-top:6px; border-top:1px dashed rgba(128,128,128,0.28);">'
                    f'{_gerar_html_barras(e_cred, e_deb, titulo_sub=sub_titulo)}'
                    f'</div>'
                )
            html_corpo = "".join(blocos_emp)
        else:
            html_corpo = _gerar_html_barras(entradas, saidas)

    elif modo_exibicao == "Gráfico de Pizza":
        if mostrar_separado:
            emps_no_bloco = sorted(df_bloco["empresa"].unique().tolist())
            blocos_emp = []
            for emp in emps_no_bloco:
                df_e = df_bloco[df_bloco["empresa"] == emp]
                e_cred = float(df_e["credito"].sum())
                e_deb = float(df_e["debito"].sum())
                e_sal = e_cred - e_deb
                e_cor = COR_AZUL_PRINCIPAL if e_sal >= 0 else COR_LARANJA_PRINCIPAL
                sub_titulo = f'{emp} — Saldo: <span style="color:{e_cor};">{formatar_brl(e_sal)}</span>'
                blocos_emp.append(
                    f'<div style="padding-top:6px; border-top:1px dashed rgba(128,128,128,0.28);">'
                    f'{_gerar_svg_pizza(e_cred, e_deb, titulo_sub=sub_titulo)}'
                    f'</div>'
                )
            html_corpo = "".join(blocos_emp)
        else:
            html_corpo = _gerar_svg_pizza(entradas, saidas)

    with st.container(border=True):
        st.markdown(html_topo + html_corpo, unsafe_allow_html=True)


def ordenar_creditos_no_final(
    df_pivot: pd.DataFrame,
    df_referencia: pd.DataFrame,
    col_cred: str = "credito",
    col_deb: str = "debito"
) -> pd.DataFrame:
    """Ordena o índice para que categorias de Crédito fiquem nas últimas linhas, antes do TOTAL."""
    if df_pivot.empty:
        return df_pivot

    totais_cat = df_referencia.groupby("categoria")[[col_deb, col_cred]].sum()
    cats_credito = set(totais_cat[totais_cat[col_cred] > totais_cat[col_deb]].index)

    has_total = False
    total_row = None
    idx_names = list(df_pivot.index.names)

    if isinstance(df_pivot.index, pd.MultiIndex):
        mask_tot = df_pivot.index.get_level_values(0).astype(str).str.startswith("TOTAL")
        if mask_tot.any():
            has_total = True
            total_row = df_pivot[mask_tot]
            df_body = df_pivot[~mask_tot].copy()
        else:
            df_body = df_pivot.copy()

        cat_level = idx_names.index("categoria") if "categoria" in idx_names else 0
        df_body["_is_cred"] = df_body.index.get_level_values(cat_level).isin(cats_credito).astype(int)

        sort_cols = ["_is_cred"]
        for i in range(len(idx_names)):
            col_s = f"_sort_{i}"
            df_body[col_s] = df_body.index.get_level_values(i).astype(str)
            sort_cols.append(col_s)

        df_body = df_body.sort_values(sort_cols).drop(columns=sort_cols)
    else:
        mask_tot = df_pivot.index.astype(str).str.startswith("TOTAL")
        if mask_tot.any():
            has_total = True
            total_row = df_pivot[mask_tot]
            df_body = df_pivot[~mask_tot].copy()
        else:
            df_body = df_pivot.copy()

        df_body["_is_cred"] = df_body.index.isin(cats_credito).astype(int)
        df_body["_sort_0"] = df_body.index.astype(str)
        df_body = df_body.sort_values(["_is_cred", "_sort_0"]).drop(columns=["_is_cred", "_sort_0"])

    if has_total and total_row is not None:
        df_body = pd.concat([df_body, total_row])
        df_body.index.names = idx_names

    return df_body


def aplicar_cores_excel(writer, sheet_name: str):
    """Aplica Azul (#005CB9) para positivos e Laranja (#F36F21) para negativos nas planilhas exportadas."""
    ws = writer.sheets[sheet_name]
    font_pos = Font(color="005CB9")
    font_neg = Font(color="F36F21")
    font_bold_pos = Font(color="005CB9", bold=True)
    font_bold_neg = Font(color="F36F21", bold=True)
    fill_total = PatternFill(start_color="EEF4FA", end_color="EEF4FA", fill_type="solid")

    for row in ws.iter_rows(min_row=2):
        is_total_row = any(
            isinstance(c.value, str) and c.value.strip().upper().startswith("TOTAL")
            for c in row[:4]
        )
        for cell in row:
            if is_total_row:
                cell.fill = fill_total
                if isinstance(cell.value, str):
                    cell.font = Font(bold=True)
            if isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0.00"
                if cell.value < -0.004:
                    cell.font = font_bold_neg if is_total_row else font_neg
                elif cell.value > 0.004:
                    cell.font = font_bold_pos if is_total_row else font_pos

def colorir_entrada_saida_styler(val):
    """Aplica cor e fundo suave diferenciando Entrada (Azul - Crédito) e Saída (Laranja - Débito)."""
    if isinstance(val, (int, float, np.number)) and not pd.isna(val):
        if val < -0.004:
            return (
                f"color: {COR_LARANJA_PRINCIPAL}; "
                f"background-color: rgba(243, 111, 33, 0.14); "
                f"font-weight: 600;"
            )
        elif val > 0.004:
            return (
                f"color: {COR_AZUL_PRINCIPAL}; "
                f"background-color: rgba(0, 92, 185, 0.14); "
                f"font-weight: 600;"
            )
    return "background-color: rgba(128, 128, 128, 0.05); opacity: 0.75;"