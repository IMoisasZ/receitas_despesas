import streamlit as st
import database as db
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
# BARRA LATERAL (LOGO, CADASTRO, IMPORTAÇÃO E EXCLUSÃO TOTAL POR EMPRESA)
# ==============================================================================
with st.sidebar:
    renderizar_logo_sidebar()
    st.header("Cadastro & Importação")
    empresas_df = db.listar_empresas()
    lista_nomes = ["+ Nova Empresa"] + empresas_df["nome"].tolist()

    escolha_empresa = st.selectbox("Empresa:", lista_nomes)

    if escolha_empresa == "+ Nova Empresa":
        novo_nome = st.text_input("Nome da empresa (ex: INJETAQ, DESTAQ):").strip().upper()
        if st.button("Cadastrar Empresa", use_container_width=True, type="primary") and novo_nome:
            db.obter_ou_criar_empresa(novo_nome)
            st.success(f"Empresa {novo_nome} cadastrada!")
            st.rerun()
        empresa_id_import = None
        empresa_nome_import = None
    else:
        empresa_nome_import = escolha_empresa
        empresa_id_import = int(empresas_df.loc[empresas_df["nome"] == empresa_nome_import, "id"].iloc[0])

    if empresa_id_import:
        arquivo = st.file_uploader(f"Planilha Excel ({empresa_nome_import})", type=["xlsx", "xls"])

        if arquivo and st.button("Processar e Gravar no SQLite", type="primary", use_container_width=True):
            with st.spinner("Substituindo base anterior e gravando novos lançamentos..."):
                df_proc = processar_planilha_rateio(arquivo)
                db.limpar_dados_empresa(empresa_id_import)
                db.inserir_lancamentos(empresa_id_import, df_proc, arquivo.name)
            st.session_state.pop("df_previsao_atual", None)
            st.success(f"Base de {empresa_nome_import} substituída com {len(df_proc)} lançamentos!")
            st.rerun()

        # Exclusão total dos dados da empresa (exibida apenas se houver registros gravados)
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
                    st.success(f"Todos os dados de {empresa_nome_import} foram removidos!")
                    st.rerun()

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

mask_pendentes_geral = (
    df_todos["categoria"].isna() | (df_todos["categoria"].str.strip() == "") |
    df_todos["subcategoria"].isna() | (df_todos["subcategoria"].str.strip() == "")
)
qtd_pendentes_geral = int(mask_pendentes_geral.sum())

tab_ajustes, tab_cards, tab_empresas, tab_resumo, tab_relatorio, tab_favorecido, tab_previsao = st.tabs([
    f"1. Ajustes Pendentes ({qtd_pendentes_geral})",
    "2. Cards Mensais",
    "3. Análise por Empresa",
    "4. Resumo & Gráficos",
    "5. Relatório Ano/Mês",
    "6. Análise por Favorecido",
    "7. Previsões & Exportação Completa"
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