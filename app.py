import streamlit as st
import database as db
from analises_departamento import render_analises_departamento
from centro_custo_cadastro import render_tela_cadastro_centro_custo
from excel_processor import processar_planilha_rateio
from theme import (
    aplicar_tema_corporativo,
    obter_caminho_logo,
    renderizar_cabecalho,
    renderizar_logo_sidebar,
)
from views import (
    render_tab_ajustes,
    render_tab_cards,
    render_tab_empresas,
    render_tab_favorecido,
    render_tab_previsao,
    render_tab_relatorio,
    render_tab_resumo,
)

logo_ico = obter_caminho_logo()
st.set_page_config(
    page_title="Rateio & Previsão | INJETAQ & DESTAQ",
    page_icon=str(logo_ico) if logo_ico else "📊",
    layout="wide",
)

db.init_db()
aplicar_tema_corporativo()
renderizar_cabecalho()

df_todos = db.buscar_todos_lancamentos()

# ==============================================================================
# BARRA LATERAL (LOGO, CADASTRO, IMPORTAÇÃO, CENTROS DE CUSTO E EXCLUSÃO)
# ==============================================================================
with st.sidebar:
    renderizar_logo_sidebar()
    st.header("Cadastro & Importação")
    empresas_df = db.listar_empresas()
    lista_nomes = [""] + ["+ Nova Empresa"] + empresas_df["nome"].tolist()

    if "uploader_key_seq" not in st.session_state:
        st.session_state["uploader_key_seq"] = 0

    if st.session_state.pop("limpar_importacao_sidebar", False):
        st.session_state["escolha_empresa_sidebar"] = ""
        st.session_state["uploader_key_seq"] += 1

    if st.session_state.get("escolha_empresa_sidebar") not in lista_nomes:
        st.session_state["escolha_empresa_sidebar"] = ""

    escolha_empresa = st.selectbox(
        "Empresa:",
        lista_nomes,
        key="escolha_empresa_sidebar",
    )

    if escolha_empresa == "+ Nova Empresa":
        novo_nome = " ".join(
            st.text_input("Nome da empresa (ex: INJETAQ, DESTAQ):").strip().upper().split()
        )
        if st.button("Cadastrar Empresa", use_container_width=True, type="primary") and novo_nome:
            db.obter_ou_criar_empresa(novo_nome)
            st.session_state["msg_import_sidebar"] = f"Empresa {novo_nome} cadastrada!"
            st.session_state["limpar_importacao_sidebar"] = True
            st.rerun()
        empresa_id_import = None
        empresa_nome_import = None
    elif escolha_empresa:
        empresa_nome_import = escolha_empresa
        empresa_id_import = int(empresas_df.loc[empresas_df["nome"] == empresa_nome_import, "id"].iloc[0])
    else:
        empresa_id_import = None
        empresa_nome_import = None

    if "msg_import_sidebar" in st.session_state:
        st.success(st.session_state.pop("msg_import_sidebar"))

    if empresa_id_import:
        uploader_key = f"upload_planilha_{empresa_id_import}_{st.session_state['uploader_key_seq']}"
        arquivo = st.file_uploader(
            f"Planilha Excel ({empresa_nome_import})",
            type=["xlsx", "xls"],
            key=uploader_key,
        )

        if arquivo and st.button("Processar e Gravar", type="primary", use_container_width=True):
            try:
                with st.spinner("Substituindo base anterior e gravando novos lançamentos..."):
                    df_proc = processar_planilha_rateio(arquivo)
                    db.limpar_dados_empresa(empresa_id_import)
                    db.inserir_lancamentos(empresa_id_import, df_proc, arquivo.name)
                    db.aplicar_regras_centro_custo_empresa(empresa_id_import)
                st.session_state.pop("df_previsao_atual", None)
                qtd_sem_cat = int(
                    (
                        df_proc["categoria"].isna()
                        | (df_proc["categoria"].astype(str).str.strip() == "")
                        | df_proc["subcategoria"].isna()
                        | (df_proc["subcategoria"].astype(str).str.strip() == "")
                    ).sum()
                )
                st.session_state["msg_import_sidebar"] = (
                    f"Base de {empresa_nome_import} substituída com {len(df_proc)} lançamentos "
                    f"({qtd_sem_cat} pendentes)!"
                )
                st.session_state["limpar_importacao_sidebar"] = True
                st.rerun()
            except Exception as exc:
                st.error(f"Erro ao importar planilha: {exc}")

        qtd_reg_empresa = (
            int((df_todos["empresa"] == empresa_nome_import).sum())
            if not df_todos.empty
            else 0
        )

        if qtd_reg_empresa > 0:
            st.divider()
            with st.expander(f"Remover Dados ({empresa_nome_import})"):
                st.warning(
                    f"Esta ação excluirá permanentemente **todos os {qtd_reg_empresa:,} lançamentos** "
                    f"da empresa **{empresa_nome_import}**."
                )
                confirmar_exclusao = st.checkbox(
                    f"Confirmo que desejo apagar 100% dos dados de {empresa_nome_import}",
                    key=f"chk_del_{empresa_id_import}",
                )
                if st.button(
                    f"Excluir Todos os Dados de {empresa_nome_import}",
                    disabled=not confirmar_exclusao,
                    use_container_width=True,
                    key=f"btn_del_{empresa_id_import}",
                ):
                    db.limpar_dados_empresa(empresa_id_import)
                    st.session_state.pop("df_previsao_atual", None)
                    st.session_state["msg_import_sidebar"] = (
                        f"Todos os dados de {empresa_nome_import} foram removidos!"
                    )
                    st.session_state["limpar_importacao_sidebar"] = True
                    st.rerun()

    st.divider()
    st.subheader("Cadastros Auxiliares")
    if "mostrar_cadastro_cc" not in st.session_state:
        st.session_state["mostrar_cadastro_cc"] = False

    rotulo_btn_cc = (
        "← Voltar ao Painel Principal"
        if st.session_state["mostrar_cadastro_cc"]
        else "Centros de Custo"
    )
    if st.button(rotulo_btn_cc, use_container_width=True, key="btn_toggle_centro_custo"):
        st.session_state["mostrar_cadastro_cc"] = not st.session_state["mostrar_cadastro_cc"]
        st.rerun()

# ==============================================================================
# TELA AUXILIAR: CADASTRO DE CENTROS DE CUSTO
# ==============================================================================
if st.session_state.get("mostrar_cadastro_cc", False):
    render_tela_cadastro_centro_custo(str(db.DB_PATH))
    st.stop()

# ==============================================================================
# VALIDAÇÃO DE BASE E NAVEGAÇÃO ENTRE ABAS
# ==============================================================================
if empresas_df.empty:
    st.info("Cadastre uma empresa na barra lateral e importe a planilha Excel para começar.")
    st.stop()

if df_todos.empty:
    st.warning("Nenhum lançamento encontrado no banco de dados. Faça o upload de uma planilha na barra lateral.")
    st.stop()

todas_empresas_lista = empresas_df["nome"].tolist()

cat_vazia = df_todos["categoria"].isna() | (df_todos["categoria"].astype(str).str.strip() == "")
sub_vazia = df_todos["subcategoria"].isna() | (df_todos["subcategoria"].astype(str).str.strip() == "")
mask_pendentes_geral = cat_vazia | sub_vazia
qtd_pendentes_geral = int(mask_pendentes_geral.sum())

(
    tab_ajustes,
    tab_cards,
    tab_empresas,
    tab_resumo,
    tab_relatorio,
    tab_favorecido,
    tab_previsao,
    tab_departamento,
) = st.tabs([
    f"1. Ajustes Pendentes ({qtd_pendentes_geral})",
    "2. Cards Mensais",
    "3. Análise por Empresa",
    "4. Resumo & Gráficos",
    "5. Relatório Ano/Mês",
    "6. Análise por Favorecido",
    "7. Previsões & Exportação Completa",
    "8. Análise por Departamento",
])

with tab_ajustes:
    render_tab_ajustes(df_todos, mask_pendentes_geral, qtd_pendentes_geral, todas_empresas_lista)

with tab_cards:
    render_tab_cards(df_todos, qtd_pendentes_geral, todas_empresas_lista)

with tab_empresas:
    render_tab_empresas(df_todos, qtd_pendentes_geral, todas_empresas_lista)

with tab_resumo:
    render_tab_resumo(df_todos, qtd_pendentes_geral, todas_empresas_lista)

with tab_relatorio:
    render_tab_relatorio(df_todos, qtd_pendentes_geral, todas_empresas_lista)

with tab_favorecido:
    render_tab_favorecido(df_todos, qtd_pendentes_geral, todas_empresas_lista)

with tab_previsao:
    render_tab_previsao(df_todos, empresas_df, qtd_pendentes_geral, todas_empresas_lista)

with tab_departamento:
    render_analises_departamento(df_todos, qtd_pendentes_geral, todas_empresas_lista)