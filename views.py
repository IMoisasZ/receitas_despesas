import io
import re
import unicodedata
import streamlit as st
import pandas as pd
import numpy as np
import database as db
from forecaster import METODOS_DISPONIVEIS, executar_previsao
from relatorio_pdf import gerar_pdf_bytes, gerar_pdf_previsao_bytes, gerar_pdf_unificado_bytes
from theme import COR_AZUL_PRINCIPAL, COR_LARANJA_PRINCIPAL
from ui_components import (
    aplicar_cores_excel,
    colorir_entrada_saida_styler,
    colorir_valores_styler,
    ordenar_creditos_no_final,
    renderizar_card_mensal,
    seletor_escopo_empresa,
)


def _normalizar_texto(texto: object) -> str:
    """Remove acentos, deixa em minúsculas e padroniza espaços para comparar nomes de métodos."""
    if texto is None or (isinstance(texto, float) and np.isnan(texto)):
        return ""
    s = str(texto).strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.split())


def _descrever_metodo(metodo: object) -> dict[str, str]:
    """Retorna título, explicação simples, fórmula e observação sobre dados insuficientes."""
    m = _normalizar_texto(metodo)
    aviso_dados = (
        "Atenção: alguns métodos podem apresentar valor R$ 0,00 quando não há quantidade suficiente "
        "de informações ou meses com dados na janela histórica para gerar o cálculo."
    )

    if any(k in m for k in ("zero", "zerar", "nao recorrente", "não recorrente")):
        return {
            "titulo": str(metodo),
            "explicacao": (
                "Zera o valor projetado da categoria/subcategoria nos meses futuros, "
                "independentemente do histórico. Útil para encerrar itens ou desconsiderar eventos pontuais."
            ),
            "formula": "Valor Base = R$ 0,00  |  Valor c/ Ajuste = R$ 0,00",
            "aviso_dados": aviso_dados,
        }
    if "mediana" in m:
        return {
            "titulo": str(metodo),
            "explicacao": (
                "Ordena os valores mensais da própria categoria/subcategoria na janela histórica "
                "do menor para o maior e pega o valor central (ou a média dos dois centrais se houver quantidade par). "
                "Evita distorções por meses atípicos."
            ),
            "formula": "Valor Base = Mediana([Valor_m1, Valor_m2, ..., Valor_mn])  ×  (1 + Ajuste% / 100)",
            "aviso_dados": aviso_dados,
        }
    if any(k in m for k in ("maximo", "máximo", "maior")):
        return {
            "titulo": str(metodo),
            "explicacao": (
                "Pega o maior valor mensal da própria categoria/subcategoria dentro da janela histórica escolhida. "
                "Indicado para cenários de pico ou teto do valor da linha."
            ),
            "formula": "Valor Base = Máximo([Valor_m1, Valor_m2, ..., Valor_mn])  ×  (1 + Ajuste% / 100)",
            "aviso_dados": aviso_dados,
        }
    if any(k in m for k in ("minimo", "mínimo", "menor")):
        return {
            "titulo": str(metodo),
            "explicacao": (
                "Pega o menor valor mensal da própria categoria/subcategoria dentro da janela histórica escolhida. "
                "Indicado para cenários de piso ou menor valor observado da linha."
            ),
            "formula": "Valor Base = Mínimo([Valor_m1, Valor_m2, ..., Valor_mn])  ×  (1 + Ajuste% / 100)",
            "aviso_dados": aviso_dados,
        }
    if any(k in m for k in ("ultimo", "último", "atual")):
        return {
            "titulo": str(metodo),
            "explicacao": (
                "Usa o valor da própria categoria/subcategoria no último mês da janela histórica "
                "e aplica o percentual de ajuste definido."
            ),
            "formula": "Valor Base = Valor(Último Mês da Janela)  ×  (1 + Ajuste% / 100)",
            "aviso_dados": aviso_dados,
        }
    if "media" in m or "média" in m or m == "":
        return {
            "titulo": str(metodo) if str(metodo).strip() else "Média",
            "explicacao": (
                "Soma os valores mensais da própria categoria/subcategoria na janela histórica "
                "e divide pela quantidade de meses."
            ),
            "formula": "Valor Base = (Σ Valor_mensal) / Qtd_Meses  ×  (1 + Ajuste% / 100)",
            "aviso_dados": aviso_dados,
        }

    return {
        "titulo": str(metodo),
        "explicacao": (
            f"Aplica a regra do método '{metodo}' sobre o valor mensal da categoria/subcategoria "
            "na janela histórica e multiplica pelo fator de ajuste percentual."
        ),
        "formula": "Valor Base = Método(Valor_mensal da Linha)  ×  (1 + Ajuste% / 100)",
        "aviso_dados": aviso_dados,
    }


def _calcular_base_metodo_previa(
    df_hist: pd.DataFrame,
    meses_hist: list[str],
    metodo: object,
    preencher_meses_vazios: bool = True
) -> tuple[float, int, str]:
    """
    Calcula o valor base mensal diretamente do valor da categoria/subcategoria
    para o método escolhido.
    Retorna: (valor_base, qtd_meses_com_lancamento, natureza_movimento)
    """
    if df_hist.empty or not meses_hist:
        return 0.0, 0, "Sem dados"

    df_janela = df_hist[df_hist["ano_mes"].isin(meses_hist)].copy()
    if df_janela.empty:
        return 0.0, 0, "Sem dados"

    deb = pd.to_numeric(df_janela["debito"], errors="coerce").fillna(0.0)
    cred = pd.to_numeric(df_janela["credito"], errors="coerce").fillna(0.0)

    soma_deb = float(deb.sum())
    soma_cred = float(cred.sum())

    if soma_deb > 0 and soma_cred == 0:
        df_janela["valor_linha"] = deb
        natureza = "Saída (Débito)"
    elif soma_cred > 0 and soma_deb == 0:
        df_janela["valor_linha"] = cred
        natureza = "Entrada (Crédito)"
    else:
        df_janela["valor_linha"] = np.where(deb > 0, deb, cred)
        natureza = "Saída (Débito)" if soma_deb >= soma_cred else "Entrada (Crédito)"

    serie_existente = df_janela.groupby("ano_mes")["valor_linha"].sum()
    qtd_meses_ativos = int((serie_existente != 0).sum())

    if preencher_meses_vazios:
        serie = serie_existente.reindex(meses_hist, fill_value=0.0)
    else:
        serie = serie_existente[serie_existente.index.isin(meses_hist)]

    serie = pd.to_numeric(serie, errors="coerce").dropna()
    if serie.empty:
        return 0.0, qtd_meses_ativos, natureza

    m = _normalizar_texto(metodo)

    if any(k in m for k in ("zero", "zerar", "nao recorrente", "não recorrente")):
        return 0.0, qtd_meses_ativos, natureza
    if "mediana" in m:
        return float(np.median(serie.to_numpy(dtype=float))), qtd_meses_ativos, natureza
    if any(k in m for k in ("maximo", "máximo", "maior")):
        return float(np.max(serie.to_numpy(dtype=float))), qtd_meses_ativos, natureza
    if any(k in m for k in ("minimo", "mínimo", "menor")):
        return float(np.min(serie.to_numpy(dtype=float))), qtd_meses_ativos, natureza
    if any(k in m for k in ("ultimo", "último", "atual")):
        serie_ord = serie.sort_index()
        return float(serie_ord.iloc[-1]), qtd_meses_ativos, natureza
    if "media" in m or "média" in m or m == "":
        return float(np.mean(serie.to_numpy(dtype=float))), qtd_meses_ativos, natureza

    return float(np.mean(serie.to_numpy(dtype=float))), qtd_meses_ativos, natureza


def render_tab_ajustes(
    df_todos: pd.DataFrame,
    mask_pendentes_geral: pd.Series,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
    """
    Aba 1 - Ajustes Pendentes em 2 etapas sequenciais + Rateios (Fixos e Manuais/Aprendidos).
    """
    from centro_custo_cadastro import listar_centros_custo
    df_cc_cad = listar_centros_custo(str(db.DB_PATH))

    cc_ativos = df_cc_cad[df_cc_cad["ativo"]].copy() if (not df_cc_cad.empty and "ativo" in df_cc_cad.columns) else df_cc_cad.copy()
    validos_por_empresa: dict[str, set[str]] = {}
    opcoes_cc_por_empresa: dict[str, list[str]] = {}
    mapa_rotulo_para_chave: dict[str, str] = {}

    if not cc_ativos.empty:
        for emp_nome, grp in cc_ativos.groupby("empresa"):
            emp_up = str(emp_nome).strip().upper()
            chaves = set()
            opcoes_emp = []
            for _, r in grp.iterrows():
                sigla_cod = str(r.get("sigla_cod_interno") or "").strip().upper()
                cod_int = str(r.get("cod_interno") or "").strip().upper()
                desc = str(r.get("descricao") or "").strip().upper()
                dept = str(r.get("departamento") or "").strip().upper()
                if sigla_cod:
                    chaves.add(sigla_cod)
                if cod_int:
                    chaves.add(cod_int)

                chave_principal = sigla_cod if sigla_cod else cod_int
                if chave_principal:
                    rotulo = f"{chave_principal} — {desc}" + (f" [{dept}]" if dept else "")
                    opcoes_emp.append(rotulo)
                    mapa_rotulo_para_chave[rotulo] = chave_principal

            validos_por_empresa[emp_up] = chaves
            opcoes_cc_por_empresa[emp_up] = sorted(set(opcoes_emp))

    todas_opcoes_cc = sorted(mapa_rotulo_para_chave.keys())
    mapa_emp_nome_id = {
        str(row["empresa"]).strip().upper(): int(row["empresa_id"])
        for _, row in df_todos[["empresa_id", "empresa"]].drop_duplicates().iterrows()
    }

    # ==========================================================================
    # ETAPA 1: AJUSTE DE CATEGORIA E SUBCATEGORIA
    # ==========================================================================
    if qtd_pendentes_geral > 0:
        st.info("**Etapa 1 de 2 — Classificação de Categoria e Subcategoria**")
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
        ].dropna().drop_duplicates()

        mapa_cat_sub = (
            df_validos.groupby("categoria")["subcategoria"]
            .apply(lambda s: sorted(s.unique().tolist()))
            .to_dict()
        )

        categorias_cadastradas = sorted(mapa_cat_sub.keys())
        subcategorias_cadastradas = sorted(df_validos["subcategoria"].unique().tolist())

        if st.session_state.pop("limpar_campos_lote", False):
            st.session_state["fav_lote_sel"] = ""
            st.session_state["cat_lote"] = ""
            st.session_state["sub_lote"] = ""

        favs_pendentes = sorted(df_pendentes["favorecido"].dropna().unique().tolist())
        opcoes_fav = [""] + favs_pendentes
        fav_sel = ""
        focar_fav = False

        with st.expander("Preenchimento rápido em lote (por Favorecido)", expanded=True):
            if not favs_pendentes:
                st.info("Nenhum favorecido pendente para o filtro atual.")
            else:
                if st.session_state.get("fav_lote_sel") not in opcoes_fav:
                    st.session_state["fav_lote_sel"] = ""

                col_f1, col_f2, col_f3, col_f4 = st.columns([3, 2, 2, 1.5], vertical_alignment="bottom")

                fav_sel = col_f1.selectbox("Favorecido com pendência:", opcoes_fav, key="fav_lote_sel")
                cat_lote = col_f2.selectbox(
                    "Categoria (cadastradas):",
                    [""] + categorias_cadastradas,
                    key="cat_lote"
                )

                subs_filtradas = mapa_cat_sub.get(cat_lote, []) if cat_lote else []
                if st.session_state.get("sub_lote") not in ([""] + subs_filtradas):
                    st.session_state["sub_lote"] = ""

                sub_lote = col_f3.selectbox(
                    "Subcategoria (vinculada):",
                    [""] + subs_filtradas,
                    key="sub_lote",
                    disabled=(not cat_lote)
                )

                if col_f4.button("Aplicar ao Favorecido", use_container_width=True):
                    if fav_sel and cat_lote and sub_lote:
                        alvo = df_pendentes[df_pendentes["favorecido"] == fav_sel].copy()
                        alvo["categoria"] = cat_lote
                        alvo["subcategoria"] = sub_lote
                        db.atualizar_categorias_lote(alvo)
                        st.session_state["limpar_campos_lote"] = True
                        st.session_state["focar_fav_grade"] = False
                        st.session_state["msg_lote_sucesso"] = (
                            f"{len(alvo)} registros de '{fav_sel}' atualizados!"
                        )
                        st.rerun()
                    else:
                        st.warning("Selecione o Favorecido, a Categoria e a Subcategoria.")

                focar_fav = st.checkbox(
                    "Mostrar na grade apenas os registros do Favorecido selecionado",
                    value=False,
                    key="focar_fav_grade"
                )

        if "msg_lote_sucesso" in st.session_state:
            st.success(st.session_state.pop("msg_lote_sucesso"))

        df_grade = df_pendentes.copy()
        if focar_fav and fav_sel:
            df_grade = df_grade[df_grade["favorecido"] == fav_sel].copy()

        st.subheader(f"Edição Individual na Grade ({len(df_grade)} registros)")
        cols_edicao = [
            "id", "empresa", "data", "favorecido", "historico", "centro_custo",
            "debito", "credito", "categoria", "subcategoria"
        ]

        df_editado = st.data_editor(
            df_grade[cols_edicao],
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
        return

    # ==========================================================================
    # ETAPA 2: AJUSTE DE CENTROS DE CUSTO (VAZIOS OU NÃO CADASTRADOS)
    # ==========================================================================
    st.success("1º Ajuste de Categoria e Subcategoria — Status: OK!")
    st.info("**Etapa 2 de 2 — Validação, Regras Automáticas e Ajuste de Centros de Custo**")

    if df_cc_cad.empty:
        st.warning(
            "Nenhum Centro de Custo cadastrado no banco de dados. "
            "Abra **Centros de Custo** na barra lateral para importar ou cadastrar a base oficial."
        )
        return

    def _cc_eh_invalido(row: pd.Series) -> bool:
        cc_val = str(row["centro_custo"]).strip().upper() if pd.notna(row["centro_custo"]) else ""
        if cc_val in ("", "NAN", "NONE", "NULL"):
            return True
        emp_val = str(row["empresa"]).strip().upper() if pd.notna(row["empresa"]) else ""
        conjunto_valido = validos_por_empresa.get(emp_val)
        if not conjunto_valido:
            conjunto_valido = set().union(*validos_por_empresa.values()) if validos_por_empresa else set()
        return cc_val not in conjunto_valido

    mask_cc_pendente = df_todos.apply(_cc_eh_invalido, axis=1)
    qtd_cc_pendente = int(mask_cc_pendente.sum())

    if qtd_cc_pendente == 0:
        st.success("2º Ajuste de Centro de Custo — Status: OK! Todos os lançamentos estão com Centro de Custo válido.")
    else:
        st.error(
            f"Existem **{qtd_cc_pendente} lançamentos** com Centro de Custo vazio ou não cadastrado "
            "na base oficial de Centros de Custo. Ao alterar, a regra é salva automaticamente para futuras importações."
        )

        emp_cc_opcoes = ["Todas as Empresas"] + todas_empresas_lista
        emp_cc_sel = st.selectbox("Filtrar pendências de Centro de Custo por Empresa:", emp_cc_opcoes, key="filtro_emp_cc")

        df_pend_cc = df_todos[mask_cc_pendente].copy()
        if emp_cc_sel != "Todas as Empresas":
            df_pend_cc = df_pend_cc[df_pend_cc["empresa"] == emp_cc_sel].copy()

        if st.session_state.pop("limpar_campos_lote_cc", False):
            st.session_state["cc_atual_lote_sel"] = ""
            st.session_state["fav_cc_lote_sel"] = ""
            st.session_state["novo_cc_lote_sel"] = ""

        cc_atuais_disp = sorted(
            df_pend_cc["centro_custo"].fillna("<VAZIO>").astype(str).str.strip().unique().tolist()
        )
        favs_cc_disp = sorted(df_pend_cc["favorecido"].dropna().unique().tolist())

        opcoes_cc_origem = [""] + cc_atuais_disp
        opcoes_fav_cc = [""] + favs_cc_disp

        if emp_cc_sel != "Todas as Empresas" and emp_cc_sel in opcoes_cc_por_empresa:
            opcoes_destino_cc = [""] + opcoes_cc_por_empresa[emp_cc_sel]
        else:
            opcoes_destino_cc = [""] + todas_opcoes_cc

        with st.expander("Substituição rápida em lote e criação de regra automática", expanded=True):
            if st.session_state.get("cc_atual_lote_sel") not in opcoes_cc_origem:
                st.session_state["cc_atual_lote_sel"] = ""
            if st.session_state.get("fav_cc_lote_sel") not in opcoes_fav_cc:
                st.session_state["fav_cc_lote_sel"] = ""
            if st.session_state.get("novo_cc_lote_sel") not in opcoes_destino_cc:
                st.session_state["novo_cc_lote_sel"] = ""

            c_cc1, c_cc2, c_cc3, c_cc4 = st.columns([2.2, 2.5, 3.3, 1.5], vertical_alignment="bottom")

            cc_orig_sel = c_cc1.selectbox(
                "Centro de Custo atual (inválido/vazio):",
                opcoes_cc_origem,
                key="cc_atual_lote_sel",
                help="Selecione um código inválido/vazio para substituir todos os lançamentos com esse código."
            )
            fav_cc_sel = c_cc2.selectbox(
                "Favorecido (opcional):",
                opcoes_fav_cc,
                key="fav_cc_lote_sel",
                help="Preencha para filtrar e salvar regra específica para o favorecido."
            )
            novo_cc_rotulo = c_cc3.selectbox(
                "Novo Centro de Custo (cadastrado):",
                opcoes_destino_cc,
                key="novo_cc_lote_sel"
            )

            if c_cc4.button("Aplicar e Salvar Regra", use_container_width=True, key="btn_aplicar_cc_lote"):
                if not novo_cc_rotulo:
                    st.warning("Selecione o novo Centro de Custo cadastrado.")
                elif not cc_orig_sel and not fav_cc_sel:
                    st.warning("Selecione pelo menos o Centro de Custo atual ou um Favorecido para aplicar em lote.")
                else:
                    alvo_cc = df_pend_cc.copy()
                    if cc_orig_sel:
                        if cc_orig_sel == "<VAZIO>":
                            alvo_cc = alvo_cc[
                                alvo_cc["centro_custo"].isna()
                                | (alvo_cc["centro_custo"].astype(str).str.strip() == "")
                            ]
                        else:
                            alvo_cc = alvo_cc[
                                alvo_cc["centro_custo"].fillna("").astype(str).str.strip().str.upper() == cc_orig_sel.upper()
                            ]
                    if fav_cc_sel:
                        alvo_cc = alvo_cc[alvo_cc["favorecido"] == fav_cc_sel]

                    if alvo_cc.empty:
                        st.warning("Nenhum lançamento encontrado com a combinação de filtros selecionada.")
                    else:
                        chave_cc_nova = mapa_rotulo_para_chave[novo_cc_rotulo]
                        regras_lote = []
                        for emp_u, grp_emp in alvo_cc.groupby("empresa"):
                            emp_k = str(emp_u).strip().upper()
                            emp_id_k = mapa_emp_nome_id.get(emp_k)
                            if emp_id_k is None:
                                continue
                            regras_lote.append({
                                "empresa_id": emp_id_k,
                                "cc_origem": cc_orig_sel if cc_orig_sel else "<VAZIO>",
                                "favorecido": fav_cc_sel if fav_cc_sel else "",
                                "historico": "",
                                "novo_centro_custo": chave_cc_nova,
                            })

                        for r_item in regras_lote:
                            db.salvar_regras_centro_custo(
                                empresa_id=r_item["empresa_id"],
                                regras=[r_item],
                                aplicar_nos_lancamentos_atuais=True,
                            )

                        st.session_state["limpar_campos_lote_cc"] = True
                        st.session_state["focar_cc_grade"] = False
                        st.session_state["msg_cc_lote_sucesso"] = (
                            f"{len(alvo_cc)} lançamento(s) atualizado(s) para '{chave_cc_nova}' e regra salva para próximas importações!"
                        )
                        st.rerun()

            focar_cc = st.checkbox(
                "Mostrar na grade apenas os registros filtrados acima",
                value=False,
                key="focar_cc_grade"
            )

        if "msg_cc_lote_sucesso" in st.session_state:
            st.success(st.session_state.pop("msg_cc_lote_sucesso"))

        df_grade_cc = df_pend_cc.copy()
        if focar_cc:
            if cc_orig_sel:
                if cc_orig_sel == "<VAZIO>":
                    df_grade_cc = df_grade_cc[
                        df_grade_cc["centro_custo"].isna()
                        | (df_grade_cc["centro_custo"].astype(str).str.strip() == "")
                    ]
                else:
                    df_grade_cc = df_grade_cc[
                        df_grade_cc["centro_custo"].fillna("").astype(str).str.strip().str.upper() == cc_orig_sel.upper()
                    ]
            if fav_cc_sel:
                df_grade_cc = df_grade_cc[df_grade_cc["favorecido"] == fav_cc_sel]

        st.subheader(f"Edição Individual na Grade ({len(df_grade_cc)} registros)")

        df_grade_cc_ui = df_grade_cc.copy()
        df_grade_cc_ui["cc_atual_exib"] = df_grade_cc_ui["centro_custo"].fillna("<VAZIO>")
        df_grade_cc_ui["novo_centro_custo"] = ""

        cols_edicao_cc = [
            "id", "empresa", "data", "favorecido", "historico",
            "categoria", "subcategoria", "debito", "credito",
            "cc_atual_exib", "novo_centro_custo"
        ]

        df_editado_cc = st.data_editor(
            df_grade_cc_ui[cols_edicao_cc],
            use_container_width=True,
            hide_index=True,
            disabled=[
                "id", "empresa", "data", "favorecido", "historico",
                "categoria", "subcategoria", "debito", "credito", "cc_atual_exib"
            ],
            column_config={
                "id": st.column_config.NumberColumn("ID", width="small"),
                "empresa": st.column_config.TextColumn("Empresa", width="small"),
                "data": st.column_config.TextColumn("Data", width="small"),
                "favorecido": st.column_config.TextColumn("Favorecido"),
                "historico": st.column_config.TextColumn("Histórico"),
                "categoria": st.column_config.TextColumn("Categoria", width="medium"),
                "subcategoria": st.column_config.TextColumn("Subcategoria", width="medium"),
                "debito": st.column_config.NumberColumn("Débito (R$)", format="%.2f"),
                "credito": st.column_config.NumberColumn("Crédito (R$)", format="%.2f"),
                "cc_atual_exib": st.column_config.TextColumn("CC Atual (Inválido)", width="medium"),
                "novo_centro_custo": st.column_config.SelectboxColumn(
                    "Novo Centro de Custo",
                    options=[""] + todas_opcoes_cc,
                    width="large",
                    required=False
                ),
            },
            key="editor_pendentes_cc"
        )

        if st.button("Salvar Ajustes e Regras de Centro de Custo", type="primary", key="btn_salvar_cc_grade"):
            linhas_alteradas = df_editado_cc[
                df_editado_cc["novo_centro_custo"].notna()
                & (df_editado_cc["novo_centro_custo"].astype(str).str.strip() != "")
            ].copy()

            if linhas_alteradas.empty:
                st.info("Selecione o 'Novo Centro de Custo' em pelo menos uma linha antes de salvar.")
            else:
                erros_emp = []
                regras_a_salvar = []
                for _, row in linhas_alteradas.iterrows():
                    rotulo_esc = str(row["novo_centro_custo"]).strip()
                    chave_nova = mapa_rotulo_para_chave.get(rotulo_esc, "")
                    emp_row = str(row["empresa"]).strip().upper()
                    emp_id_row = mapa_emp_nome_id.get(emp_row)
                    if emp_row in validos_por_empresa and chave_nova not in validos_por_empresa[emp_row]:
                        erros_emp.append(
                            f"ID {row['id']}: '{chave_nova}' não pertence à empresa {emp_row}"
                        )
                    elif emp_id_row is not None:
                        cc_orig_row = str(row["cc_atual_exib"] or "<VAZIO>").strip().upper()
                        fav_row = str(row["favorecido"] or "").strip().upper()
                        regras_a_salvar.append({
                            "empresa_id": emp_id_row,
                            "cc_origem": cc_orig_row if cc_orig_row else "<VAZIO>",
                            "favorecido": fav_row,
                            "historico": "",
                            "novo_centro_custo": chave_nova,
                        })

                if erros_emp:
                    st.error("Centro de custo incompatível com a empresa:\n- " + "\n- ".join(erros_emp))
                else:
                    por_emp_regras: dict[int, list[dict]] = {}
                    for rg in regras_a_salvar:
                        por_emp_regras.setdefault(rg["empresa_id"], []).append(rg)

                    for eid_r, lista_r in por_emp_regras.items():
                        db.salvar_regras_centro_custo(
                            empresa_id=eid_r,
                            regras=lista_r,
                            aplicar_nos_lancamentos_atuais=True,
                        )
                    st.success(
                        f"{len(regras_a_salvar)} regra(s) de Centro de Custo salva(s) e aplicada(s)!"
                    )
                    st.rerun()

    # Gerenciador de Regras Salvas de Centro de Custo
    with st.expander("Regras Salvas de Centro de Custo (aplicadas automaticamente na importação)", expanded=False):
        df_regras_cc = db.listar_regras_centro_custo()
        if df_regras_cc.empty:
            st.caption("Nenhuma regra de Centro de Custo cadastrada ainda.")
        else:
            for _, rg_row in df_regras_cc.iterrows():
                r_c1, r_c2, r_c3 = st.columns([4.5, 1.5, 1.0], vertical_alignment="center")
                fav_txt = rg_row["favorecido"] if rg_row["favorecido"] else "<QUALQUER FAVORECIDO>"
                orig_txt = rg_row["cc_origem"] if rg_row["cc_origem"] else "<VAZIO>"
                r_c1.write(
                    f"**{rg_row['empresa']}** — Origem: `{orig_txt}` | Favorecido: `{fav_txt}` "
                    f"→ **`{rg_row['novo_centro_custo']}`**"
                )
                if r_c2.button("Reaplicar", key=f"btn_reap_regra_{rg_row['id']}", use_container_width=True):
                    n_ap = db.aplicar_regras_centro_custo_empresa(int(rg_row["empresa_id"]))
                    st.success(f"Regra reaplicada ({n_ap} lançamento(s) atualizado(s)).")
                    st.rerun()
                if r_c3.button("Excluir", key=f"btn_del_regra_{rg_row['id']}", use_container_width=True):
                    db.excluir_regra_centro_custo(int(rg_row["id"]))
                    st.rerun()

    # ==========================================================================
    # BLOCO DE RATEIOS (FIXOS SALVOS E MANUAIS COM MEMÓRIA AUTOMÁTICA)
    # ==========================================================================
    st.divider()
    st.subheader("Rateios de Lançamentos (Fixos Salvos e Manuais Automáticos)")

    if "msg_rateio_sucesso" in st.session_state:
        st.success(st.session_state.pop("msg_rateio_sucesso"))

    chaves_cc_disponiveis = sorted(
        {k for s in validos_por_empresa.values() for k in s}
        | set(df_todos["centro_custo"].dropna().astype(str).str.strip().str.upper().tolist())
    )
    cats_disp_rateio = [""] + sorted(df_todos["categoria"].dropna().astype(str).str.strip().unique().tolist())
    subs_disp_rateio = [""] + sorted(df_todos["subcategoria"].dropna().astype(str).str.strip().unique().tolist())

    # 1) Cadastrar Rateio Fixo (Template reutilizável em %)
    with st.expander("Cadastrar Novo Rateio Fixo (em %)", expanded=False):
        rf_c1, rf_c2 = st.columns([2, 3])
        nome_rf = rf_c1.text_input("Nome do Rateio Fixo *", placeholder="Ex.: RATEIO OPERACIONAL 60/40", key="rf_nome_input")
        desc_rf = rf_c2.text_input("Descrição", placeholder="Ex.: Divide custos compartilhados", key="rf_desc_input")

        df_rf_base = pd.DataFrame(
            [
                {"centro_custo": chaves_cc_disponiveis[0] if chaves_cc_disponiveis else "", "categoria": "", "subcategoria": "", "percentual": 50.0},
                {"centro_custo": chaves_cc_disponiveis[1] if len(chaves_cc_disponiveis) > 1 else (chaves_cc_disponiveis[0] if chaves_cc_disponiveis else ""), "categoria": "", "subcategoria": "", "percentual": 50.0},
            ]
        )
        df_rf_edit = st.data_editor(
            df_rf_base,
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            column_config={
                "centro_custo": st.column_config.SelectboxColumn("Centro de Custo *", options=[""] + chaves_cc_disponiveis, required=True),
                "categoria": st.column_config.SelectboxColumn("Categoria (opcional)", options=cats_disp_rateio),
                "subcategoria": st.column_config.SelectboxColumn("Subcategoria (opcional)", options=subs_disp_rateio),
                "percentual": st.column_config.NumberColumn("Percentual (%)", min_value=0.0, max_value=100.0, step=0.01, format="%.2f"),
            },
            key="editor_novo_rateio_fixo",
        )
        soma_rf = float(pd.to_numeric(df_rf_edit["percentual"], errors="coerce").fillna(0.0).sum()) if not df_rf_edit.empty else 0.0
        st.caption(f"Soma atual do rateio fixo: **{soma_rf:.2f}%** (deve fechar em 100,00%).")

        if st.button("Salvar Rateio Fixo", type="primary", key="btn_salvar_rf"):
            try:
                novo_rf_id = db.rateio_service.criar_rateio_fixo(
                    nome=nome_rf,
                    descricao=desc_rf,
                    itens=df_rf_edit.to_dict(orient="records"),
                )
                st.session_state["msg_rateio_sucesso"] = f"Rateio fixo salvo com sucesso (ID #{novo_rf_id})."
                st.rerun()
            except Exception as exc:
                st.error(f"Erro ao salvar rateio fixo: {exc}")

    # 2) Aplicar Rateio Fixo ou Manual em um Lançamento existente
    with st.expander("Aplicar Rateio em um Lançamento (Substitui valor original pelos rateios)", expanded=True):
        emp_rat_opcoes = ["Todas as Empresas"] + todas_empresas_lista
        emp_rat_sel = st.selectbox("Empresa do lançamento:", emp_rat_opcoes, key="flt_emp_rateio_lanc")

        df_base_rat = df_todos.copy()
        if emp_rat_sel != "Todas as Empresas":
            df_base_rat = df_base_rat[df_base_rat["empresa"] == emp_rat_sel].copy()

        busca_rat = st.text_input(
            "Buscar lançamento por ID, Favorecido, Histórico ou Centro de Custo:",
            placeholder="Ex.: ENERGIA, NF, 123...",
            key="txt_busca_lanc_rateio",
        )
        if busca_rat and busca_rat.strip():
            termo_r = busca_rat.strip().lower()
            df_base_rat = df_base_rat[
                df_base_rat["id"].astype(str).str.contains(termo_r, na=False)
                | df_base_rat["favorecido"].fillna("").str.lower().str.contains(termo_r, na=False)
                | df_base_rat["historico"].fillna("").str.lower().str.contains(termo_r, na=False)
                | df_base_rat["centro_custo"].fillna("").str.lower().str.contains(termo_r, na=False)
            ]

        if df_base_rat.empty:
            st.info("Nenhum lançamento encontrado com esse filtro.")
        else:
            df_lim = df_base_rat.head(200)
            mapa_lanc_rat = {
                f"#{int(r['id'])} | {r['empresa']} | {r['data']} | {r['favorecido'] or '-'} | {r['historico'] or '-'} | "
                f"Déb: R$ {float(r['debito'] or 0):.2f} | Créd: R$ {float(r['credito'] or 0):.2f}": int(r["id"])
                for _, r in df_lim.iterrows()
            }
            lanc_label_sel = st.selectbox("Selecione o lançamento para ratear:", list(mapa_lanc_rat.keys()), key="sel_lanc_para_ratear")
            lanc_id_alvo = mapa_lanc_rat[lanc_label_sel]
            lanc_row_alvo = df_lim[df_lim["id"] == lanc_id_alvo].iloc[0]

            deb_alvo = float(lanc_row_alvo["debito"] or 0.0)
            cred_alvo = float(lanc_row_alvo["credito"] or 0.0)
            st.write(
                f"**Registro selecionado #{lanc_id_alvo}:** Favorecido: `{lanc_row_alvo['favorecido'] or '-'}` | "
                f"Histórico: `{lanc_row_alvo['historico'] or '-'}` | "
                f"**Débito:** R$ {deb_alvo:,.2f} | **Crédito:** R$ {cred_alvo:,.2f}"
            )

            tipo_aplic_rateio = st.radio(
                "Como deseja ratear este lançamento?",
                ["Chamar Rateio Fixo Salvo", "Rateio Manual (com memória por Favorecido + Histórico)"],
                horizontal=True,
                key="radio_tipo_aplic_rateio",
            )

            if tipo_aplic_rateio == "Chamar Rateio Fixo Salvo":
                fixos_disp = db.rateio_service.listar_rateios_fixos(
                    empresa_id=mapa_emp_nome_id.get(str(lanc_row_alvo["empresa"]).strip().upper())
                )
                if not fixos_disp:
                    st.warning("Nenhum rateio fixo cadastrado ainda. Cadastre um acima.")
                else:
                    mapa_fixos_sel = {f"{f['nome']} ({len(f['itens'])} itens)": f for f in fixos_disp}
                    nome_fixo_esc = st.selectbox("Selecione o rateio fixo:", list(mapa_fixos_sel.keys()), key="sel_fixo_aplicar")
                    fixo_escolhido = mapa_fixos_sel[nome_fixo_esc]

                    df_itens_fixo = pd.DataFrame(fixo_escolhido["itens"])
                    st.dataframe(df_itens_fixo, use_container_width=True, hide_index=True)

                    if st.button("Confirmar e Aplicar Rateio Fixo", type="primary", key="btn_aplicar_rf_lanc"):
                        try:
                            filhos_ids = db.rateio_service.aplicar_rateio_fixo(
                                lancamento_id=lanc_id_alvo,
                                rateio_fixo_id=int(fixo_escolhido["id"]),
                            )
                            st.session_state.pop("df_previsao_atual", None)
                            st.session_state["msg_rateio_sucesso"] = (
                                f"Rateio fixo '{fixo_escolhido['nome']}' aplicado ao lançamento #{lanc_id_alvo}! "
                                f"Valor original excluído das somas e substituído por {len(filhos_ids)} lançamentos rateados."
                            )
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Erro ao aplicar rateio fixo: {exc}")

            else:
                df_man_base = pd.DataFrame(
                    [
                        {
                            "centro_custo": str(lanc_row_alvo["centro_custo"] or "").strip().upper(),
                            "categoria": str(lanc_row_alvo["categoria"] or "").strip().upper(),
                            "subcategoria": str(lanc_row_alvo["subcategoria"] or "").strip().upper(),
                            "percentual": 50.0,
                        },
                        {
                            "centro_custo": "",
                            "categoria": str(lanc_row_alvo["categoria"] or "").strip().upper(),
                            "subcategoria": str(lanc_row_alvo["subcategoria"] or "").strip().upper(),
                            "percentual": 50.0,
                        },
                    ]
                )
                df_man_edit = st.data_editor(
                    df_man_base,
                    num_rows="dynamic",
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "centro_custo": st.column_config.SelectboxColumn("Centro de Custo *", options=[""] + chaves_cc_disponiveis, required=True),
                        "categoria": st.column_config.SelectboxColumn("Categoria", options=cats_disp_rateio),
                        "subcategoria": st.column_config.SelectboxColumn("Subcategoria", options=subs_disp_rateio),
                        "percentual": st.column_config.NumberColumn("Percentual (%)", min_value=0.0, max_value=100.0, step=0.01, format="%.2f"),
                    },
                    key=f"editor_rateio_manual_{lanc_id_alvo}",
                )
                soma_man = float(pd.to_numeric(df_man_edit["percentual"], errors="coerce").fillna(0.0).sum()) if not df_man_edit.empty else 0.0
                st.caption(f"Soma atual do rateio manual: **{soma_man:.2f}%** (deve fechar em 100,00%).")

                memorizar_man = st.checkbox(
                    "Salvar este rateio na memória (vincular a Favorecido + Histórico para reaplicar automaticamente em novas entradas)",
                    value=True,
                    key=f"chk_mem_rateio_{lanc_id_alvo}",
                )

                if st.button("Confirmar e Aplicar Rateio Manual", type="primary", key="btn_aplicar_man_lanc"):
                    try:
                        filhos_ids = db.rateio_service.aplicar_rateio_manual(
                            lancamento_id=lanc_id_alvo,
                            itens=df_man_edit.to_dict(orient="records"),
                            memorizar=memorizar_man,
                        )
                        st.session_state.pop("df_previsao_atual", None)
                        st.session_state["msg_rateio_sucesso"] = (
                            f"Rateio manual aplicado ao lançamento #{lanc_id_alvo}! "
                            f"Gerados {len(filhos_ids)} lançamentos rateados"
                            f"{' e regra salva para próximas importações' if memorizar_man else ''}."
                        )
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Erro ao aplicar rateio manual: {exc}")

    # 3) Gerenciar Rateios Fixos e Rateios Manuais Aprendidos Salvos
    with st.expander("Rateios Fixos e Manuais Aprendidos Salvos", expanded=False):
        fixos_cad = db.rateio_service.listar_rateios_fixos()
        st.markdown("**Rateios Fixos Cadastrados**")
        if not fixos_cad:
            st.caption("Nenhum rateio fixo salvo.")
        else:
            for fx in fixos_cad:
                fc1, fc2 = st.columns([5, 1], vertical_alignment="center")
                resumo_itens = ", ".join(
                    f"{it['centro_custo']} ({it['percentual']:.2f}%)" for it in fx["itens"]
                )
                fc1.write(f"**{fx['nome']}** — {resumo_itens}")
                if fc2.button("Excluir", key=f"del_rf_{fx['id']}", use_container_width=True):
                    db.rateio_service.excluir_rateio_fixo(int(fx["id"]))
                    st.rerun()

        st.divider()
        aprendidos_cad = db.rateio_service.listar_rateios_aprendidos()
        st.markdown("**Rateios Manuais Salvos na Memória (Favorecido + Histórico)**")
        if not aprendidos_cad:
            st.caption("Nenhum rateio manual salvo na memória ainda.")
        else:
            for ap in aprendidos_cad:
                ac1, ac2 = st.columns([5, 1], vertical_alignment="center")
                resumo_ap = ", ".join(
                    f"{it['centro_custo']} ({it['percentual']:.2f}%)" for it in ap["itens"]
                )
                ac1.write(
                    f"**Favorecido:** `{ap['favorecido_original'] or '-'}` | "
                    f"**Histórico:** `{ap['historico_original'] or '-'}` → {resumo_ap}"
                )
                if ac2.button("Excluir", key=f"del_ra_{ap['id']}", use_container_width=True):
                    db.rateio_service.excluir_rateio_aprendido(int(ap["id"]))
                    st.rerun()


def render_tab_cards(
    df_todos: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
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


def render_tab_empresas(
    df_todos: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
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


def render_tab_resumo(
    df_todos: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 para liberar o painel executivo.")
        return

    col_m1, col_m2, col_m3 = st.columns([1.2, 1.2, 2])
    meses_disp = sorted(df_todos["ano_mes"].unique().tolist())
    mes_ini_res = col_m1.selectbox("De (Ano/Mês):", meses_disp, index=0, key="res_ini")
    mes_fim_res = col_m2.selectbox("Até (Ano/Mês):", meses_disp, index=len(meses_disp) - 1, key="res_fim")
    with col_m3:
        df_res_escopo, mostrar_col_emp_res, sufixo_res_emp, titulo_escopo_res = seletor_escopo_empresa(
            df_todos, todas_empresas_lista, key_prefix="aba_resumo"
        )

    st.subheader(f"Painel Executivo — {titulo_escopo_res}")

    df_kpi = df_res_escopo[
        (df_res_escopo["ano_mes"] >= mes_ini_res) & (df_res_escopo["ano_mes"] <= mes_fim_res)
    ].copy()
    df_kpi["saldo"] = df_kpi["credito"] - df_kpi["debito"]

    try:
        pdf_bytes, indicadores_pdf = gerar_pdf_bytes(
            df_periodo=df_kpi,
            titulo_escopo=titulo_escopo_res,
            periodo_label=f"{mes_ini_res} a {mes_fim_res}",
            df_prev=None,
        )
        st.download_button(
            label="Exportar Relatório Executivo e Indicadores em PDF (.pdf)",
            data=pdf_bytes,
            file_name=f"relatorio_executivo_{sufixo_res_emp}_{mes_ini_res}_a_{mes_fim_res}.pdf",
            mime="application/pdf",
            type="primary",
            key=f"btn_pdf_resumo_{sufixo_res_emp}_{mes_ini_res}_{mes_fim_res}",
        )
    except Exception as e:
        st.error(f"Não foi possível gerar o PDF agora: {e}")
        indicadores_pdf = {
            "indice_cobertura": 0.0,
            "volatilidade_saldo": 0.0,
            "concentracao_top5_saidas_pct": 0.0,
            "concentracao_top5_entradas_pct": 0.0,
        }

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

    ind1, ind2, ind3, ind4 = st.columns(4)
    ind1.metric("Índice de Cobertura (Ent/Saí)", f"{indicadores_pdf['indice_cobertura']:.2f}x")
    ind2.metric("Volatilidade Saldo Mensal", f"R$ {indicadores_pdf['volatilidade_saldo']:,.2f}")
    ind3.metric("Concentração Top 5 Saídas", f"{indicadores_pdf['concentracao_top5_saidas_pct']:.1f}%")
    ind4.metric("Concentração Top 5 Entradas", f"{indicadores_pdf['concentracao_top5_entradas_pct']:.1f}%")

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


def render_tab_relatorio(
    df_todos: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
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
        df_rel_escopo, mostrar_col_emp_rel, sufixo_rel_emp, titulo_escopo_rel = seletor_escopo_empresa(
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

    col_dl1, col_dl2 = st.columns(2)
    col_dl1.download_button(
        label=f"Baixar Relatório Realizado ({rel_ini} a {rel_fim}) em Excel (.xlsx)",
        data=buffer.getvalue(),
        file_name=f"relatorio_realizado_{sufixo_rel_emp}_{rel_ini}_a_{rel_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key=f"btn_xlsx_rel_{sufixo_rel_emp}_{rel_ini}_{rel_fim}",
    )

    try:
        pdf_rel_bytes, _ = gerar_pdf_bytes(
            df_periodo=df_rel,
            titulo_escopo=titulo_escopo_rel,
            periodo_label=f"{rel_ini} a {rel_fim}",
            df_prev=None,
        )
        col_dl2.download_button(
            label=f"Baixar Relatório Gerencial + Indicadores ({rel_ini} a {rel_fim}) em PDF (.pdf)",
            data=pdf_rel_bytes,
            file_name=f"relatorio_gerencial_{sufixo_rel_emp}_{rel_ini}_a_{rel_fim}.pdf",
            mime="application/pdf",
            use_container_width=True,
            key=f"btn_pdf_rel_{sufixo_rel_emp}_{rel_ini}_{rel_fim}",
        )
    except Exception as e:
        col_dl2.error(f"Erro ao gerar PDF: {e}")


def render_tab_favorecido(
    df_todos: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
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


def render_tab_previsao(
    df_todos: pd.DataFrame,
    empresas_df: pd.DataFrame,
    qtd_pendentes_geral: int,
    todas_empresas_lista: list[str]
):
    if qtd_pendentes_geral > 0:
        st.warning("Conclua a classificação das categorias pendentes na Aba 1 antes de configurar as previsões.")
        return

    st.subheader("Configuração de Parâmetros e Janelas de Previsão")

    df_prev_escopo, mostrar_col_emp_prev, sufixo_prev_emp, titulo_escopo_prev = seletor_escopo_empresa(
        df_todos, todas_empresas_lista, key_prefix="aba_previsao"
    )
    empresas_no_escopo_prev = sorted(df_prev_escopo["empresa"].unique().tolist())
    meses_disponiveis = sorted(df_prev_escopo["ano_mes"].unique().tolist())

    col_p1, col_p2, col_p3, col_p4 = st.columns(4)
    hist_inicio = col_p1.selectbox("Início Base Histórica:", meses_disponiveis, index=0, key="prev_hist_ini")
    hist_fim = col_p2.selectbox("Fim Base Histórica:", meses_disponiveis, index=len(meses_disponiveis) - 1, key="prev_hist_fim")

    prev_inicio = col_p3.text_input("Início Previsão (AAAA-MM):", value="2026-11", key="prev_ini_txt")
    prev_fim = col_p4.text_input("Fim Previsão (AAAA-MM):", value="2027-04", key="prev_fim_txt")

    st.markdown("#### Método de Cálculo por Categoria / Subcategoria")

    opcoes_metodo_global = ["Personalizado (manter por linha)"] + list(METODOS_DISPONIVEIS)
    metodo_global_key = f"metodo_global_{sufixo_prev_emp}_{hist_inicio}_{hist_fim}"
    ultimo_metodo_key = f"ultimo_metodo_global_{sufixo_prev_emp}_{hist_inicio}_{hist_fim}"
    versao_editor_key = f"versao_editor_regras_{sufixo_prev_emp}_{hist_inicio}_{hist_fim}"

    if versao_editor_key not in st.session_state:
        st.session_state[versao_editor_key] = 0

    col_mg1, col_mg2 = st.columns([2, 2], vertical_alignment="bottom")
    metodo_global_sel = col_mg1.selectbox(
        "Aplicar método a todas as linhas (e ajustar itens específicos abaixo):",
        opcoes_metodo_global,
        index=0,
        key=metodo_global_key,
        help="Ao escolher um método aqui, todas as linhas da grade abaixo mudam na hora. Depois você pode editar linhas específicas ou o Ajuste (%) de cada uma."
    )
    preencher_zeros = col_mg2.checkbox(
        "Considerar meses sem lançamento como R$ 0",
        value=True,
        key="chk_preencher_zeros_previa",
        help="Marque para incluir meses sem movimentação como 0 na série histórica; desmarque para calcular apenas sobre os meses com lançamento."
    )

    ultimo_metodo = st.session_state.get(ultimo_metodo_key, "Personalizado (manter por linha)")
    if metodo_global_sel != ultimo_metodo:
        st.session_state[ultimo_metodo_key] = metodo_global_sel
        if metodo_global_sel != "Personalizado (manter por linha)":
            st.session_state[versao_editor_key] += 1

    if metodo_global_sel != "Personalizado (manter por linha)":
        info_metodo = _descrever_metodo(metodo_global_sel)
        with st.container(border=True):
            st.markdown(
                f"**Como funciona — {info_metodo['titulo']}**  \n"
                f"{info_metodo['explicacao']}  \n"
                f"**Cálculo:** `{info_metodo['formula']}`"
            )
            st.warning(info_metodo["aviso_dados"])

    df_hist_janela = df_prev_escopo[
        (df_prev_escopo["ano_mes"] >= hist_inicio) & (df_prev_escopo["ano_mes"] <= hist_fim)
    ].copy()
    meses_hist_janela = sorted(df_hist_janela["ano_mes"].unique().tolist())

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
        df_regras_base = df_regras_todas[["empresa", "categoria", "subcategoria", "metodo", "fator_ajuste"]].copy()
        disabled_cols = ["empresa", "categoria", "subcategoria", "tipo_mov"]
        cols_ui = ["empresa", "categoria", "subcategoria", "tipo_mov", "metodo", "ajuste_pct"]
    else:
        df_regras_base = (
            df_regras_todas[["categoria", "subcategoria", "metodo", "fator_ajuste"]]
            .drop_duplicates(subset=["categoria", "subcategoria"])
            .sort_values(["categoria", "subcategoria"])
            .reset_index(drop=True)
        )
        disabled_cols = ["categoria", "subcategoria", "tipo_mov"]
        cols_ui = ["categoria", "subcategoria", "tipo_mov", "metodo", "ajuste_pct"]

    tipos_mov = []
    for _, row in df_regras_base.iterrows():
        if mostrar_col_emp_prev:
            sub_m = df_prev_escopo[
                (df_prev_escopo["empresa"] == row["empresa"])
                & (df_prev_escopo["categoria"] == row["categoria"])
                & (df_prev_escopo["subcategoria"] == row["subcategoria"])
            ]
        else:
            sub_m = df_prev_escopo[
                (df_prev_escopo["categoria"] == row["categoria"])
                & (df_prev_escopo["subcategoria"] == row["subcategoria"])
            ]
        s_cred = float(pd.to_numeric(sub_m["credito"], errors="coerce").fillna(0.0).sum())
        s_deb = float(pd.to_numeric(sub_m["debito"], errors="coerce").fillna(0.0).sum())
        tipos_mov.append("Entrada (Crédito)" if s_cred > s_deb else "Saída (Débito)")

    df_regras_base["tipo_mov"] = tipos_mov

    if metodo_global_sel != "Personalizado (manter por linha)":
        df_regras_base["metodo"] = metodo_global_sel

    df_regras_base["ajuste_pct"] = np.round(((df_regras_base["fator_ajuste"] - 1.0) * 100.0).clip(lower=-100.0), 2)

    regras_mestre_key = f"regras_mestre_{sufixo_prev_emp}_{hist_inicio}_{hist_fim}"
    prev_editor_key_ref = f"prev_editor_key_ref_{sufixo_prev_emp}_{hist_inicio}_{hist_fim}"

    def _montar_chave_linha(df_in: pd.DataFrame) -> pd.Series:
        if mostrar_col_emp_prev:
            return (
                df_in["empresa"].astype(str)
                + "||"
                + df_in["categoria"].astype(str)
                + "||"
                + df_in["subcategoria"].astype(str)
            )
        return df_in["categoria"].astype(str) + "||" + df_in["subcategoria"].astype(str)

    if metodo_global_sel != "Personalizado (manter por linha)" and st.session_state.get(f"aplicou_global_{metodo_global_key}") != metodo_global_sel:
        st.session_state[regras_mestre_key] = df_regras_base.copy()
        st.session_state[f"aplicou_global_{metodo_global_key}"] = metodo_global_sel
    elif metodo_global_sel == "Personalizado (manter por linha)":
        st.session_state.pop(f"aplicou_global_{metodo_global_key}", None)
        if regras_mestre_key not in st.session_state:
            st.session_state[regras_mestre_key] = df_regras_base.copy()
        else:
            mestre_ant = st.session_state[regras_mestre_key].copy()
            mestre_ant["_k"] = _montar_chave_linha(mestre_ant)
            base_nova = df_regras_base.copy()
            base_nova["_k"] = _montar_chave_linha(base_nova)
            mapa_met = dict(zip(mestre_ant["_k"], mestre_ant["metodo"]))
            mapa_adj = dict(zip(mestre_ant["_k"], mestre_ant["ajuste_pct"]))
            base_nova["metodo"] = base_nova["_k"].map(mapa_met).fillna(base_nova["metodo"])
            base_nova["ajuste_pct"] = base_nova["_k"].map(mapa_adj).fillna(base_nova["ajuste_pct"])
            st.session_state[regras_mestre_key] = base_nova.drop(columns=["_k"]).reset_index(drop=True)

    old_ed_key = st.session_state.get(prev_editor_key_ref)
    if old_ed_key and old_ed_key in st.session_state:
        estado_ed = st.session_state[old_ed_key]
        mestre_atual = st.session_state[regras_mestre_key].copy()
        mestre_atual["_k"] = _montar_chave_linha(mestre_atual)

        if isinstance(estado_ed, dict) and "edited_rows" in estado_ed:
            ult_flt_df = st.session_state.get(f"ult_flt_df_{old_ed_key}")
            if ult_flt_df is not None and not ult_flt_df.empty:
                ult_flt_df = ult_flt_df.copy()
                ult_flt_df["_k"] = _montar_chave_linha(ult_flt_df)
                for r_idx_str, changes in estado_ed.get("edited_rows", {}).items():
                    r_idx = int(r_idx_str)
                    if 0 <= r_idx < len(ult_flt_df):
                        k_val = ult_flt_df.iloc[r_idx]["_k"]
                        mask_m = mestre_atual["_k"] == k_val
                        if "metodo" in changes:
                            mestre_atual.loc[mask_m, "metodo"] = changes["metodo"]
                        if "ajuste_pct" in changes:
                            mestre_atual.loc[mask_m, "ajuste_pct"] = changes["ajuste_pct"]
                st.session_state[regras_mestre_key] = mestre_atual.drop(columns=["_k"]).reset_index(drop=True)

    df_regras_trabalho = st.session_state[regras_mestre_key].copy()

    def _limpar_filtros_prev():
        st.session_state["flt_prev_cat"] = "Todas"
        st.session_state["flt_prev_sub"] = "Todas"

    st.markdown("**Filtro rápido para lançar métodos/ajustes avulsos:**")
    col_flt1, col_flt2, col_flt3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    cats_disp_flt = ["Todas"] + sorted(df_regras_trabalho["categoria"].dropna().unique().tolist())
    cat_flt_sel = col_flt1.selectbox("Filtrar Categoria:", cats_disp_flt, key="flt_prev_cat")

    if cat_flt_sel != "Todas":
        subs_disp_flt = ["Todas"] + sorted(
            df_regras_trabalho.loc[df_regras_trabalho["categoria"] == cat_flt_sel, "subcategoria"].dropna().unique().tolist()
        )
    else:
        subs_disp_flt = ["Todas"] + sorted(df_regras_trabalho["subcategoria"].dropna().unique().tolist())

    if st.session_state.get("flt_prev_sub") not in subs_disp_flt:
        st.session_state["flt_prev_sub"] = "Todas"

    sub_flt_sel = col_flt2.selectbox("Filtrar Subcategoria:", subs_disp_flt, key="flt_prev_sub")

    col_flt3.button(
        "Limpar Filtros",
        use_container_width=True,
        key="btn_limpar_flt_prev",
        on_click=_limpar_filtros_prev,
    )

    df_regras_filtrado = df_regras_trabalho.copy()
    if cat_flt_sel != "Todas":
        df_regras_filtrado = df_regras_filtrado[df_regras_filtrado["categoria"] == cat_flt_sel]
    if sub_flt_sel != "Todas":
        df_regras_filtrado = df_regras_filtrado[df_regras_filtrado["subcategoria"] == sub_flt_sel]
    df_regras_filtrado = df_regras_filtrado.reset_index(drop=True)

    st.caption(
        f"Mostrando **{len(df_regras_filtrado)}** de {len(df_regras_trabalho)} linhas. "
        "As alterações feitas antes de trocar o filtro são mantidas até você clicar em **Salvar Premissas e Calcular Previsão**. "
        "Use **Ajuste (%)** positivo (ex.: `10` ou `200`) para aumentar, ou negativo até **`-100`** "
        "(ex.: `-15` para reduzir 15% ou `-100` para zerar o valor projetado)."
    )

    editor_key = (
        f"editor_regras_{sufixo_prev_emp}_{hist_inicio}_{hist_fim}_{cat_flt_sel}_{sub_flt_sel}"
        f"_v{st.session_state[versao_editor_key]}"
    )
    st.session_state[prev_editor_key_ref] = editor_key
    st.session_state[f"ult_flt_df_{editor_key}"] = df_regras_filtrado[cols_ui].copy()

    df_regras_edit = st.data_editor(
        df_regras_filtrado[cols_ui],
        use_container_width=True,
        hide_index=True,
        disabled=disabled_cols,
        column_config={
            "empresa": st.column_config.TextColumn("Empresa"),
            "categoria": st.column_config.TextColumn("Categoria"),
            "subcategoria": st.column_config.TextColumn("Subcategoria"),
            "tipo_mov": st.column_config.TextColumn("Tipo"),
            "metodo": st.column_config.SelectboxColumn(
                "Método de Cálculo",
                options=METODOS_DISPONIVEIS,
                required=True
            ),
            "ajuste_pct": st.column_config.NumberColumn(
                "Ajuste (%)",
                min_value=-100.0,
                max_value=500.0,
                step=1.0,
                format="%.1f",
                help="Digite -15 para reduzir 15%, -100 para zerar, ou 10 para aumentar 10%."
            ),
        },
        key=editor_key
    )

    mestre_pos = st.session_state[regras_mestre_key].copy()
    mestre_pos["_k"] = _montar_chave_linha(mestre_pos)
    edit_pos = df_regras_edit.copy()
    edit_pos["_k"] = _montar_chave_linha(edit_pos)
    mapa_met_pos = dict(zip(edit_pos["_k"], edit_pos["metodo"]))
    mapa_adj_pos = dict(zip(edit_pos["_k"], edit_pos["ajuste_pct"]))
    mestre_pos["metodo"] = mestre_pos["_k"].map(mapa_met_pos).fillna(mestre_pos["metodo"])
    mestre_pos["ajuste_pct"] = mestre_pos["_k"].map(mapa_adj_pos).fillna(mestre_pos["ajuste_pct"])
    st.session_state[regras_mestre_key] = mestre_pos.drop(columns=["_k"]).reset_index(drop=True)

    df_previa_linhas = df_regras_edit.copy()
    valores_metodo = []
    valores_ajustados = []
    meses_ativos_lista = []
    sinais_mov = []

    for _, row in df_previa_linhas.iterrows():
        if mostrar_col_emp_prev:
            sub_hist = df_hist_janela[
                (df_hist_janela["empresa"] == row["empresa"])
                & (df_hist_janela["categoria"] == row["categoria"])
                & (df_hist_janela["subcategoria"] == row["subcategoria"])
            ]
        else:
            sub_hist = df_hist_janela[
                (df_hist_janela["categoria"] == row["categoria"])
                & (df_hist_janela["subcategoria"] == row["subcategoria"])
            ]

        v_base, qtd_m_ativos, natureza_linha = _calcular_base_metodo_previa(
            sub_hist, meses_hist_janela, row["metodo"], preencher_meses_vazios=preencher_zeros
        )
        pct_num = pd.to_numeric(row["ajuste_pct"], errors="coerce")
        pct_val = max(-100.0, float(0.0 if pd.isna(pct_num) else pct_num))
        fator_linha = max(0.0, 1.0 + (pct_val / 100.0))

        sinal = -1.0 if "Saída" in natureza_linha else 1.0
        valores_metodo.append(v_base * sinal)
        valores_ajustados.append(v_base * fator_linha * sinal)
        meses_ativos_lista.append(qtd_m_ativos)
        sinais_mov.append(natureza_linha)

    df_previa_linhas["Natureza"] = sinais_mov
    df_previa_linhas["Meses c/ Dados"] = meses_ativos_lista
    df_previa_linhas["Valor Método (R$/mês)"] = valores_metodo
    df_previa_linhas["Valor c/ Ajuste (R$/mês)"] = valores_ajustados

    with st.expander("Prévia em Tempo Real dos Valores Calculados (atualiza ao editar acima)", expanded=True):
        cols_previa_exib = (
            [
                "empresa", "categoria", "subcategoria", "Natureza", "metodo",
                "Meses c/ Dados", "Valor Método (R$/mês)", "ajuste_pct", "Valor c/ Ajuste (R$/mês)"
            ]
            if mostrar_col_emp_prev
            else [
                "categoria", "subcategoria", "Natureza", "metodo",
                "Meses c/ Dados", "Valor Método (R$/mês)", "ajuste_pct", "Valor c/ Ajuste (R$/mês)"
            ]
        )
        st.dataframe(
            df_previa_linhas[cols_previa_exib]
            .rename(columns={
                "empresa": "Empresa",
                "categoria": "Categoria",
                "subcategoria": "Subcategoria",
                "metodo": "Método",
                "ajuste_pct": "Ajuste (%)",
            })
            .style.format({
                "Meses c/ Dados": "{:d}",
                "Valor Método (R$/mês)": "R$ {:,.2f}",
                "Ajuste (%)": "{:+.1f}%",
                "Valor c/ Ajuste (R$/mês)": "R$ {:,.2f}",
            })
            .map(colorir_entrada_saida_styler, subset=["Valor Método (R$/mês)", "Valor c/ Ajuste (R$/mês)"]),
            use_container_width=True,
            hide_index=True,
        )

    p_ini = prev_inicio.strip()
    p_fim = prev_fim.strip()
    if not re.fullmatch(r"\d{4}-\d{2}", p_ini) or not re.fullmatch(r"\d{4}-\d{2}", p_fim):
        st.error("Informe o início e o fim da previsão no formato AAAA-MM (ex.: 2026-11).")
    elif hist_inicio > hist_fim:
        st.error("O mês inicial da base histórica deve ser menor ou igual ao mês final.")
    elif p_ini > p_fim:
        st.error("O mês inicial da previsão deve ser menor ou igual ao mês final.")

    if st.button("Salvar Premissas e Calcular Previsão", type="primary"):
        if hist_inicio > hist_fim:
            st.error("O mês inicial da base histórica deve ser menor ou igual ao mês final.")
        elif prev_inicio > prev_fim:
            st.error("O mês inicial da previsão deve ser menor ou igual ao mês final.")
        else:
            df_regras_merge = df_regras_base.copy()
            pct_series_edit = pd.to_numeric(df_regras_edit["ajuste_pct"], errors="coerce").fillna(0.0).clip(lower=-100.0)
            df_regras_edit_prep = df_regras_edit.copy()
            df_regras_edit_prep["fator_ajuste_novo"] = np.round((1.0 + (pct_series_edit / 100.0)).clip(lower=0.0), 6)
            df_regras_edit_prep["metodo_novo"] = df_regras_edit_prep["metodo"]

            chaves_merge = ["empresa", "categoria", "subcategoria"] if mostrar_col_emp_prev else ["categoria", "subcategoria"]
            df_salvar = df_regras_merge.merge(
                df_regras_edit_prep[chaves_merge + ["metodo_novo", "fator_ajuste_novo"]],
                on=chaves_merge,
                how="left"
            )
            df_salvar["metodo"] = df_salvar["metodo_novo"].fillna(df_salvar["metodo"])
            df_salvar["fator_ajuste"] = df_salvar["fator_ajuste_novo"].fillna(df_salvar["fator_ajuste"])

            resultados_empresas = []
            for emp_nome in empresas_no_escopo_prev:
                emp_id_loop = int(empresas_df.loc[empresas_df["nome"] == emp_nome, "id"].iloc[0])
                df_lanc_emp = df_prev_escopo[df_prev_escopo["empresa"] == emp_nome]

                if mostrar_col_emp_prev:
                    regras_emp_salvar = df_salvar[df_salvar["empresa"] == emp_nome][
                        ["categoria", "subcategoria", "metodo", "fator_ajuste"]
                    ].copy()
                else:
                    regras_emp_salvar = df_salvar[
                        ["categoria", "subcategoria", "metodo", "fator_ajuste"]
                    ].copy()

                db.salvar_config_previsao(emp_id_loop, regras_emp_salvar)
                df_prev_emp = executar_previsao(
                    df_lanc_emp, regras_emp_salvar, hist_inicio, hist_fim, prev_inicio, prev_fim
                )
                df_prev_emp["empresa"] = emp_nome
                resultados_empresas.append(df_prev_emp)

            st.session_state["df_previsao_atual"] = pd.concat(resultados_empresas, ignore_index=True)
            st.session_state["msg_prev_salva"] = True
            st.session_state.pop(editor_key, None)
            st.session_state.pop(regras_mestre_key, None)
            st.session_state[ultimo_metodo_key] = "Personalizado (manter por linha)"
            st.rerun()

    if st.session_state.pop("msg_prev_salva", False):
        st.success("Premissas salvas no banco e previsão recalculada com sucesso!")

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
        pivot_prev.style.format("R$ {:,.2f}").map(colorir_entrada_saida_styler),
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

    col_prev_dl1, col_prev_dl2 = st.columns(2)
    col_prev_dl1.download_button(
        label="Exportar Somente Previsão para Excel (.xlsx)",
        data=buf_prev.getvalue(),
        file_name=f"previsao_financeira_{sufixo_prev_emp}_{prev_inicio}_a_{prev_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key=f"btn_xlsx_prev_{sufixo_prev_emp}_{prev_inicio}_{prev_fim}",
    )

    try:
        pdf_prev_bytes, _ = gerar_pdf_previsao_bytes(
            df_prev=df_prev,
            titulo_escopo=titulo_escopo_prev,
            periodo_label=f"{prev_inicio} a {prev_fim}",
            df_hist_ref=df_prev_escopo,
        )
        col_prev_dl2.download_button(
            label="Exportar Relatório Executivo de Previsão em PDF (.pdf)",
            data=pdf_prev_bytes,
            file_name=f"relatorio_previsao_{sufixo_prev_emp}_{prev_inicio}_a_{prev_fim}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
            key=f"btn_pdf_prev_{sufixo_prev_emp}_{prev_inicio}_{prev_fim}",
        )
    except Exception as e:
        col_prev_dl2.error(f"Erro ao gerar PDF de previsão: {e}")

    # Exportação Unificada: Realizado + Previsão
    st.divider()
    st.subheader("Exportação Unificada (Período Realizado + Período Previsto)")

    default_real_ini = "2026-01" if "2026-01" in meses_disponiveis else (meses_disponiveis[0] if meses_disponiveis else "")
    default_real_fim = "2026-10" if "2026-10" in meses_disponiveis else (meses_disponiveis[-1] if meses_disponiveis else "")
    idx_real_ini = meses_disponiveis.index(default_real_ini) if default_real_ini in meses_disponiveis else 0
    idx_real_fim = meses_disponiveis.index(default_real_fim) if default_real_fim in meses_disponiveis else max(len(meses_disponiveis) - 1, 0)

    cu1, cu2, cu3 = st.columns([1.5, 1.5, 2])
    real_exp_ini = cu1.selectbox("Início do Realizado:", meses_disponiveis, index=idx_real_ini, key="unif_real_ini")
    real_exp_fim = cu2.selectbox("Fim do Realizado:", meses_disponiveis, index=idx_real_fim, key="unif_real_fim")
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

    col_unif_dl1, col_unif_dl2 = st.columns(2)
    col_unif_dl1.download_button(
        label=f"Baixar Excel Unificado: Realizado ({real_exp_ini} a {real_exp_fim}) + Previsão ({prev_inicio} a {prev_fim})",
        data=buf_unif.getvalue(),
        file_name=f"relatorio_completo_{sufixo_prev_emp}_{real_exp_ini}_a_{prev_fim}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key=f"btn_xlsx_unif_{sufixo_prev_emp}_{real_exp_ini}_{prev_fim}",
    )

    try:
        pdf_unif_bytes, _ = gerar_pdf_unificado_bytes(
            df_efetivado=df_real_unif,
            df_prev=df_prev,
            titulo_escopo=titulo_escopo_prev,
            periodo_label=f"Real ({real_exp_ini} a {real_exp_fim}) + Prev ({prev_inicio} a {prev_fim})",
        )
        col_unif_dl2.download_button(
            label=f"Baixar PDF Unificado: Realizado ({real_exp_ini} a {real_exp_fim}) + Previsão ({prev_inicio} a {prev_fim})",
            data=pdf_unif_bytes,
            file_name=f"relatorio_unificado_{sufixo_prev_emp}_{real_exp_ini}_a_{prev_fim}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
            key=f"btn_pdf_unif_{sufixo_prev_emp}_{real_exp_ini}_{prev_fim}",
        )
    except Exception as e:
        col_unif_dl2.error(f"Erro ao gerar PDF unificado: {e}")