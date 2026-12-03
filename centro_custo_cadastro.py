import os
import sqlite3
import pandas as pd
import streamlit as st


DEFAULT_CC_EXCEL_PATH = "ConsultaCentroCusto.xlsx"


def _get_conn(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_tabela_centros_custo(db_path: str) -> None:
    """Cria a tabela oficial e fixa de centros de custo e seus índices no SQLite."""
    with _get_conn(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS centros_custo (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa TEXT NOT NULL,
                cod_numerico INTEGER,
                cod_interno TEXT NOT NULL,
                sigla_cod_interno TEXT NOT NULL,
                sigla_grupo TEXT NOT NULL DEFAULT '',
                descricao TEXT NOT NULL DEFAULT '',
                site TEXT NOT NULL DEFAULT '',
                departamento TEXT NOT NULL DEFAULT '',
                setor TEXT NOT NULL DEFAULT '',
                secao TEXT NOT NULL DEFAULT '',
                ativo INTEGER NOT NULL DEFAULT 1,
                atualizado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                UNIQUE (empresa, cod_interno)
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cc_empresa ON centros_custo(empresa);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cc_cod_interno ON centros_custo(cod_interno);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cc_sigla_cod ON centros_custo(sigla_cod_interno);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cc_cod_num ON centros_custo(cod_numerico);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cc_dept ON centros_custo(departamento);")
        conn.commit()


def _limpar_texto(val: object, upper: bool = False) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = " ".join(str(val).strip().split())
    if s.lower() == "nan":
        return ""
    return s.upper() if upper else s


def _limpar_codigo_sub(val: object) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    try:
        f = float(val)
        if f.is_integer():
            return str(int(f))
    except Exception:
        pass
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def parse_planilha_centros_custo(source) -> pd.DataFrame:
    """Lê e padroniza a planilha ConsultaCentroCusto.xlsx para cadastro no banco."""
    xls = pd.ExcelFile(source)
    sheet_name = "Centros de Custo" if "Centros de Custo" in xls.sheet_names else xls.sheet_names[0]
    df_raw = pd.read_excel(source, sheet_name=sheet_name)
    df_raw.columns = [str(c).strip() for c in df_raw.columns]

    col_codigo = "Código" if "Código" in df_raw.columns else df_raw.columns[0]
    col_cod_num = "Unnamed: 1" if "Unnamed: 1" in df_raw.columns else df_raw.columns[1]
    col_cod_int = "Cód. Interno" if "Cód. Interno" in df_raw.columns else "Cod. Interno"
    col_desc = "Descrição" if "Descrição" in df_raw.columns else "Descricao"
    col_empresa = "Empresa"
    col_site = "Site"
    col_dept = "Departamento"
    col_setor = "Setor"
    col_secao = "Seção" if "Seção" in df_raw.columns else "Secao"
    col_ativo = "Ativo"

    mask_grupo = (
        df_raw[col_codigo].notna()
        & df_raw[col_codigo].astype(str).str.strip().str.lower().str.startswith("sigla")
    )
    grupo_ffill = df_raw[col_codigo].where(mask_grupo).ffill()
    df_raw["_sigla_grupo"] = (
        grupo_ffill.astype(str)
        .str.replace(r"(?i)^sigla\s*:\s*", "", regex=True)
        .str.strip()
        .str.upper()
    )
    df_raw.loc[grupo_ffill.isna(), "_sigla_grupo"] = ""

    df = df_raw[~mask_grupo].copy()

    rows = []
    for _, r in df.iterrows():
        empresa = _limpar_texto(r.get(col_empresa), upper=True)
        cod_interno = _limpar_texto(r.get(col_cod_int), upper=False)
        if not empresa or not cod_interno:
            continue

        cod_num_raw = pd.to_numeric(r.get(col_cod_num), errors="coerce")
        cod_numerico = int(cod_num_raw) if pd.notna(cod_num_raw) else None

        sigla_grupo = _limpar_texto(r.get("_sigla_grupo"), upper=True)
        sigla_cod_interno = f"{sigla_grupo}:{cod_interno}" if sigla_grupo else cod_interno

        dept = _limpar_texto(r.get(col_dept), upper=True)
        if dept == "CONTROLE DIMESIONAL":
            dept = "CONTROLE DIMENSIONAL"

        site = _limpar_texto(r.get(col_site), upper=True)
        if site == "CONTROLE DIMESIONAL":
            site = "CONTROLE DIMENSIONAL"

        ativo_txt = _limpar_texto(r.get(col_ativo), upper=False).lower()
        ativo = 0 if ativo_txt in ("nao", "não", "n", "0", "false", "inativo") else 1

        rows.append(
            {
                "empresa": empresa,
                "cod_numerico": cod_numerico,
                "cod_interno": cod_interno,
                "sigla_cod_interno": sigla_cod_interno,
                "sigla_grupo": sigla_grupo,
                "descricao": _limpar_texto(r.get(col_desc), upper=True),
                "site": site,
                "departamento": dept,
                "setor": _limpar_codigo_sub(r.get(col_setor)),
                "secao": _limpar_codigo_sub(r.get(col_secao)),
                "ativo": ativo,
            }
        )

    return pd.DataFrame(rows)


def importar_centros_custo_dataframe(db_path: str, df_cc: pd.DataFrame) -> dict[str, int]:
    """Insere ou atualiza (UPSERT) os centros de custo no SQLite a partir de um DataFrame."""
    init_tabela_centros_custo(db_path)
    if df_cc is None or df_cc.empty:
        return {"inseridos": 0, "atualizados": 0, "total_processados": 0}

    inseridos = 0
    atualizados = 0

    with _get_conn(db_path) as conn:
        cur = conn.cursor()
        for _, r in df_cc.iterrows():
            empresa = _limpar_texto(r.get("empresa"), upper=True)
            cod_interno = _limpar_texto(r.get("cod_interno"), upper=False)
            if not empresa or not cod_interno:
                continue

            cod_num_val = pd.to_numeric(r.get("cod_numerico"), errors="coerce")
            cod_numerico = int(cod_num_val) if pd.notna(cod_num_val) else None

            sigla_grupo = _limpar_texto(r.get("sigla_grupo"), upper=True)
            sigla_cod_interno = _limpar_texto(r.get("sigla_cod_interno"), upper=False)
            if not sigla_cod_interno:
                sigla_cod_interno = f"{sigla_grupo}:{cod_interno}" if sigla_grupo else cod_interno

            descricao = _limpar_texto(r.get("descricao"), upper=True)
            site = _limpar_texto(r.get("site"), upper=True)
            departamento = _limpar_texto(r.get("departamento"), upper=True)
            setor = _limpar_codigo_sub(r.get("setor"))
            secao = _limpar_codigo_sub(r.get("secao"))
            ativo = 1 if bool(r.get("ativo", 1)) else 0

            cur.execute(
                "SELECT id FROM centros_custo WHERE empresa = ? AND cod_interno = ?",
                (empresa, cod_interno),
            )
            existente = cur.fetchone()

            if existente is None:
                cur.execute(
                    """
                    INSERT INTO centros_custo (
                        empresa, cod_numerico, cod_interno, sigla_cod_interno,
                        sigla_grupo, descricao, site, departamento, setor, secao, ativo, atualizado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
                    """,
                    (
                        empresa,
                        cod_numerico,
                        cod_interno,
                        sigla_cod_interno,
                        sigla_grupo,
                        descricao,
                        site,
                        departamento,
                        setor,
                        secao,
                        ativo,
                    ),
                )
                inseridos += 1
            else:
                cur.execute(
                    """
                    UPDATE centros_custo
                       SET cod_numerico = ?,
                           sigla_cod_interno = ?,
                           sigla_grupo = ?,
                           descricao = ?,
                           site = ?,
                           departamento = ?,
                           setor = ?,
                           secao = ?,
                           ativo = ?,
                           atualizado_em = datetime('now', 'localtime')
                     WHERE id = ?
                    """,
                    (
                        cod_numerico,
                        sigla_cod_interno,
                        sigla_grupo,
                        descricao,
                        site,
                        departamento,
                        setor,
                        secao,
                        ativo,
                        existente["id"],
                    ),
                )
                atualizados += 1

        conn.commit()

    return {
        "inseridos": inseridos,
        "atualizados": atualizados,
        "total_processados": inseridos + atualizados,
    }


def listar_centros_custo(db_path: str) -> pd.DataFrame:
    """Retorna todos os centros de custo cadastrados na tabela fixa."""
    init_tabela_centros_custo(db_path)
    with _get_conn(db_path) as conn:
        df = pd.read_sql_query(
            """
            SELECT id, empresa, cod_numerico, cod_interno, sigla_cod_interno,
                   sigla_grupo, descricao, site, departamento, setor, secao,
                   ativo, atualizado_em
              FROM centros_custo
             ORDER BY empresa, sigla_cod_interno, cod_interno
            """,
            conn,
        )
    if not df.empty:
        df["cod_numerico"] = pd.to_numeric(df["cod_numerico"], errors="coerce").astype("Int64")
        df["ativo"] = df["ativo"].fillna(1).astype(int).astype(bool)
    return df


def salvar_centro_custo(db_path: str, registro: dict, cc_id: int | None = None) -> tuple[bool, str]:
    """Insere ou atualiza um centro de custo individual no banco."""
    init_tabela_centros_custo(db_path)
    empresa = _limpar_texto(registro.get("empresa"), upper=True)
    cod_interno = _limpar_texto(registro.get("cod_interno"), upper=False)
    if not empresa or not cod_interno:
        return False, "Preencha obrigatoriamente Empresa e Cód. Interno."

    cod_num_val = pd.to_numeric(registro.get("cod_numerico"), errors="coerce")
    cod_numerico = int(cod_num_val) if pd.notna(cod_num_val) else None
    sigla_grupo = _limpar_texto(registro.get("sigla_grupo"), upper=True)
    sigla_cod_interno = _limpar_texto(registro.get("sigla_cod_interno"), upper=False)
    if not sigla_cod_interno:
        sigla_cod_interno = f"{sigla_grupo}:{cod_interno}" if sigla_grupo else cod_interno

    descricao = _limpar_texto(registro.get("descricao"), upper=True)
    site = _limpar_texto(registro.get("site"), upper=True)
    departamento = _limpar_texto(registro.get("departamento"), upper=True)
    setor = _limpar_codigo_sub(registro.get("setor"))
    secao = _limpar_codigo_sub(registro.get("secao"))
    ativo = 1 if bool(registro.get("ativo", True)) else 0

    try:
        with _get_conn(db_path) as conn:
            cur = conn.cursor()
            if cc_id is not None:
                cur.execute(
                    """
                    UPDATE centros_custo
                       SET empresa = ?,
                           cod_numerico = ?,
                           cod_interno = ?,
                           sigla_cod_interno = ?,
                           sigla_grupo = ?,
                           descricao = ?,
                           site = ?,
                           departamento = ?,
                           setor = ?,
                           secao = ?,
                           ativo = ?,
                           atualizado_em = datetime('now', 'localtime')
                     WHERE id = ?
                    """,
                    (
                        empresa,
                        cod_numerico,
                        cod_interno,
                        sigla_cod_interno,
                        sigla_grupo,
                        descricao,
                        site,
                        departamento,
                        setor,
                        secao,
                        ativo,
                        int(cc_id),
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO centros_custo (
                        empresa, cod_numerico, cod_interno, sigla_cod_interno,
                        sigla_grupo, descricao, site, departamento, setor, secao, ativo, atualizado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
                    ON CONFLICT(empresa, cod_interno) DO UPDATE SET
                        cod_numerico = excluded.cod_numerico,
                        sigla_cod_interno = excluded.sigla_cod_interno,
                        sigla_grupo = excluded.sigla_grupo,
                        descricao = excluded.descricao,
                        site = excluded.site,
                        departamento = excluded.departamento,
                        setor = excluded.setor,
                        secao = excluded.secao,
                        ativo = excluded.ativo,
                        atualizado_em = datetime('now', 'localtime')
                    """,
                    (
                        empresa,
                        cod_numerico,
                        cod_interno,
                        sigla_cod_interno,
                        sigla_grupo,
                        descricao,
                        site,
                        departamento,
                        setor,
                        secao,
                        ativo,
                    ),
                )
            conn.commit()
        return True, f"Centro de custo '{sigla_cod_interno}' ({empresa}) salvo com sucesso."
    except sqlite3.IntegrityError as exc:
        return False, f"Conflito ao salvar centro de custo: {exc}"


def excluir_centro_custo(db_path: str, cc_id: int) -> tuple[bool, str]:
    """Remove um centro de custo pelo ID."""
    init_tabela_centros_custo(db_path)
    with _get_conn(db_path) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM centros_custo WHERE id = ?", (int(cc_id),))
        removidos = cur.rowcount
        conn.commit()
    if removidos > 0:
        return True, "Centro de custo excluído."
    return False, "Registro não encontrado."


def render_tela_cadastro_centro_custo(
    db_path: str,
    default_excel_path: str = DEFAULT_CC_EXCEL_PATH,
) -> None:
    """Tela completa para cadastro, importação e edição dos centros de custo."""
    init_tabela_centros_custo(db_path)

    st.subheader("Cadastro de Centros de Custo")
    st.caption(
        "Base oficial fixa no banco SQLite para cruzamento de lançamentos, "
        "identificação de departamento/setor e preparo do de-para e rateios."
    )

    # Bloco 1: Importação / Sincronização da planilha ConsultaCentroCusto.xlsx
    with st.expander("Importar / Sincronizar planilha de Centros de Custo (.xlsx)", expanded=False):
        col_up, col_btn = st.columns([3, 1])
        with col_up:
            uploaded_cc = st.file_uploader(
                "Selecione a planilha de centros de custo (ex.: ConsultaCentroCusto.xlsx)",
                type=["xlsx", "xls"],
                key="upload_cc_cadastro",
            )
        with col_btn:
            st.write("")
            st.write("")
            usar_padrao = st.button(
                "Importar arquivo local",
                use_container_width=True,
                disabled=not os.path.isfile(default_excel_path),
                help=f"Lê o arquivo '{default_excel_path}' na pasta do projeto."
                if os.path.isfile(default_excel_path)
                else f"Arquivo '{default_excel_path}' não encontrado na pasta atual.",
                key="btn_importar_cc_local",
            )

        fonte_dados = uploaded_cc if uploaded_cc is not None else (default_excel_path if usar_padrao else None)

        if fonte_dados is not None:
            try:
                df_preview = parse_planilha_centros_custo(fonte_dados)
                st.info(
                    f"Planilha lida com sucesso: **{len(df_preview)}** centros de custo válidos "
                    f"({(df_preview['empresa'] == 'INJETAQ').sum()} INJETAQ | "
                    f"{(df_preview['empresa'] == 'DESTAQ').sum()} DESTAQ)."
                )
                st.dataframe(df_preview.head(20), use_container_width=True, hide_index=True)

                if st.button("Confirmar gravação no banco SQLite", type="primary", key="btn_confirmar_upsert_cc"):
                    res = importar_centros_custo_dataframe(db_path, df_preview)
                    st.success(
                        f"Gravação concluída: **{res['inseridos']}** novos inseridos e "
                        f"**{res['atualizados']}** atualizados (Total: {res['total_processados']})."
                    )
                    st.rerun()
            except Exception as exc:
                st.error(f"Erro ao processar a planilha de centros de custo: {exc}")

    df_cc = listar_centros_custo(db_path)

    # Bloco 2: Indicadores rápidos do cadastro
    total_cc = len(df_cc)
    qtd_inj = int((df_cc["empresa"] == "INJETAQ").sum()) if total_cc else 0
    qtd_des = int((df_cc["empresa"] == "DESTAQ").sum()) if total_cc else 0
    qtd_sem_dept = int((df_cc["departamento"].astype(str).str.strip() == "").sum()) if total_cc else 0
    qtd_ativos = int(df_cc["ativo"].sum()) if total_cc else 0

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Cadastrados", total_cc)
    c2.metric("INJETAQ", qtd_inj)
    c3.metric("DESTAQ", qtd_des)
    c4.metric("Ativos", qtd_ativos)
    c5.metric("Sem Departamento", qtd_sem_dept)

    st.divider()

    # Bloco 3: Cadastro / Edição manual pontual
    with st.expander("Novo Centro de Custo / Edição por Registro", expanded=(total_cc == 0)):
        opcoes_edicao = ["< Novo Registro >"]
        mapa_edicao = {}
        if not df_cc.empty:
            for _, r in df_cc.iterrows():
                rotulo = f"[{r['id']}] {r['empresa']} | {r['sigla_cod_interno']} - {r['descricao']}"
                opcoes_edicao.append(rotulo)
                mapa_edicao[rotulo] = r

        sel_registro = st.selectbox("Selecionar registro para editar ou criar novo:", opcoes_edicao, key="sel_cc_form")
        reg_atual = mapa_edicao.get(sel_registro)

        with st.form("form_cadastro_centro_custo", clear_on_submit=False):
            f1, f2, f3, f4 = st.columns(4)
            with f1:
                emp_default = str(reg_atual["empresa"]) if reg_atual is not None else "INJETAQ"
                empresas_opts = ["INJETAQ", "DESTAQ"]
                if emp_default not in empresas_opts and emp_default:
                    empresas_opts.append(emp_default)
                empresa_val = st.selectbox("Empresa *", empresas_opts, index=empresas_opts.index(emp_default))
            with f2:
                sigla_val = st.text_input(
                    "Sigla Grupo",
                    value=str(reg_atual["sigla_grupo"]) if reg_atual is not None else "",
                    placeholder="Ex.: ADM, FERR, PROJ",
                )
            with f3:
                cod_int_val = st.text_input(
                    "Cód. Interno *",
                    value=str(reg_atual["cod_interno"]) if reg_atual is not None else "",
                    placeholder="Ex.: 170.1205.02",
                )
            with f4:
                cod_num_default = ""
                if reg_atual is not None and pd.notna(reg_atual["cod_numerico"]):
                    cod_num_default = str(int(reg_atual["cod_numerico"]))
                cod_num_val = st.text_input(
                    "Cód. Numérico",
                    value=cod_num_default,
                    placeholder="Ex.: 788",
                )

            f5, f6, f7 = st.columns(3)
            with f5:
                desc_val = st.text_input(
                    "Descrição *",
                    value=str(reg_atual["descricao"]) if reg_atual is not None else "",
                    placeholder="Ex.: DESPESAS - ADM",
                )
            with f6:
                site_val = st.text_input(
                    "Site",
                    value=str(reg_atual["site"]) if reg_atual is not None else "",
                    placeholder="Ex.: ADMINISTRACAO, FERRAMENTARIA",
                )
            with f7:
                dept_val = st.text_input(
                    "Departamento",
                    value=str(reg_atual["departamento"]) if reg_atual is not None else "",
                    placeholder="Ex.: ADMINISTRACAO, USINAGEM",
                )

            f8, f9, f10 = st.columns([1, 1, 2])
            with f8:
                setor_val = st.text_input(
                    "Setor",
                    value=str(reg_atual["setor"]) if reg_atual is not None else "",
                )
            with f9:
                secao_val = st.text_input(
                    "Seção",
                    value=str(reg_atual["secao"]) if reg_atual is not None else "",
                )
            with f10:
                st.write("")
                st.write("")
                ativo_val = st.checkbox(
                    "Centro de Custo Ativo",
                    value=bool(reg_atual["ativo"]) if reg_atual is not None else True,
                )

            col_save, col_del = st.columns([1, 1])
            with col_save:
                submit_cc = st.form_submit_button("Salvar Centro de Custo", type="primary", use_container_width=True)
            with col_del:
                submit_del = st.form_submit_button(
                    "Excluir Registro",
                    use_container_width=True,
                    disabled=(reg_atual is None),
                )

            if submit_cc:
                ok, msg = salvar_centro_custo(
                    db_path=db_path,
                    registro={
                        "empresa": empresa_val,
                        "sigla_grupo": sigla_val,
                        "cod_interno": cod_int_val,
                        "cod_numerico": cod_num_val,
                        "descricao": desc_val,
                        "site": site_val,
                        "departamento": dept_val,
                        "setor": setor_val,
                        "secao": secao_val,
                        "ativo": ativo_val,
                    },
                    cc_id=int(reg_atual["id"]) if reg_atual is not None else None,
                )
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

            if submit_del and reg_atual is not None:
                ok_d, msg_d = excluir_centro_custo(db_path=db_path, cc_id=int(reg_atual["id"]))
                if ok_d:
                    st.success(msg_d)
                    st.rerun()
                else:
                    st.error(msg_d)

    # Bloco 4: Consulta e edição direta na grade
    if df_cc.empty:
        st.warning("Nenhum centro de custo cadastrado ainda. Use a importação acima ou cadastre manualmente.")
        return

    st.markdown("### Base Cadastrada")
    flt1, flt2, flt3, flt4 = st.columns(4)
    with flt1:
        emp_filtro = st.selectbox("Filtrar Empresa", ["TODAS", "INJETAQ", "DESTAQ"], key="flt_cc_emp")
    with flt2:
        depts_disponiveis = ["TODOS", "(SEM DEPARTAMENTO)"] + sorted(
            [d for d in df_cc["departamento"].dropna().unique() if str(d).strip() != ""]
        )
        dept_filtro = st.selectbox("Filtrar Departamento", depts_disponiveis, key="flt_cc_dept")
    with flt3:
        status_filtro = st.selectbox("Status", ["TODOS", "ATIVOS", "INATIVOS"], key="flt_cc_status")
    with flt4:
        busca_cc = st.text_input("Buscar código ou descrição", placeholder="Ex.: 170.1205 ou USINAGEM", key="flt_cc_busca")

    df_view = df_cc.copy()
    if emp_filtro != "TODAS":
        df_view = df_view[df_view["empresa"] == emp_filtro]
    if dept_filtro == "(SEM DEPARTAMENTO)":
        df_view = df_view[df_view["departamento"].astype(str).str.strip() == ""]
    elif dept_filtro != "TODOS":
        df_view = df_view[df_view["departamento"] == dept_filtro]
    if status_filtro == "ATIVOS":
        df_view = df_view[df_view["ativo"]]
    elif status_filtro == "INATIVOS":
        df_view = df_view[~df_view["ativo"]]

    if busca_cc and busca_cc.strip():
        termo = busca_cc.strip().lower()
        mascara = (
            df_view["sigla_cod_interno"].astype(str).str.lower().str.contains(termo, na=False)
            | df_view["cod_interno"].astype(str).str.lower().str.contains(termo, na=False)
            | df_view["cod_numerico"].astype(str).str.lower().str.contains(termo, na=False)
            | df_view["descricao"].astype(str).str.lower().str.contains(termo, na=False)
            | df_view["departamento"].astype(str).str.lower().str.contains(termo, na=False)
            | df_view["site"].astype(str).str.lower().str.contains(termo, na=False)
        )
        df_view = df_view[mascara]

    st.caption(f"Exibindo {len(df_view)} de {len(df_cc)} centros de custo.")

    editado_df = st.data_editor(
        df_view[
            [
                "id",
                "empresa",
                "sigla_cod_interno",
                "cod_interno",
                "cod_numerico",
                "descricao",
                "site",
                "departamento",
                "setor",
                "secao",
                "ativo",
            ]
        ],
        use_container_width=True,
        hide_index=True,
        num_rows="fixed",
        disabled=["id", "empresa", "cod_interno"],
        column_config={
            "id": st.column_config.NumberColumn("ID", width="small"),
            "empresa": st.column_config.TextColumn("Empresa", width="small"),
            "sigla_cod_interno": st.column_config.TextColumn("Chave Sigla:Cód.", width="medium"),
            "cod_interno": st.column_config.TextColumn("Cód. Interno", width="medium"),
            "cod_numerico": st.column_config.NumberColumn("Cód. Num.", width="small"),
            "descricao": st.column_config.TextColumn("Descrição", width="large"),
            "site": st.column_config.TextColumn("Site", width="medium"),
            "departamento": st.column_config.TextColumn("Departamento", width="medium"),
            "setor": st.column_config.TextColumn("Setor", width="small"),
            "secao": st.column_config.TextColumn("Seção", width="small"),
            "ativo": st.column_config.CheckboxColumn("Ativo", width="small"),
        },
        key="editor_centros_custo",
    )

    if st.button("Salvar alterações da grade", type="primary", key="btn_salvar_grade_cc"):
        alterados = 0
        erros = []
        for _, row_ed in editado_df.iterrows():
            orig = df_view[df_view["id"] == row_ed["id"]]
            if orig.empty:
                continue
            r_orig = orig.iloc[0]
            mudou = any(
                [
                    str(row_ed["sigla_cod_interno"] or "") != str(r_orig["sigla_cod_interno"] or ""),
                    str(row_ed["cod_numerico"] if pd.notna(row_ed["cod_numerico"]) else "")
                    != str(r_orig["cod_numerico"] if pd.notna(r_orig["cod_numerico"]) else ""),
                    str(row_ed["descricao"] or "") != str(r_orig["descricao"] or ""),
                    str(row_ed["site"] or "") != str(r_orig["site"] or ""),
                    str(row_ed["departamento"] or "") != str(r_orig["departamento"] or ""),
                    str(row_ed["setor"] or "") != str(r_orig["setor"] or ""),
                    str(row_ed["secao"] or "") != str(r_orig["secao"] or ""),
                    bool(row_ed["ativo"]) != bool(r_orig["ativo"]),
                ]
            )
            if mudou:
                ok, msg = salvar_centro_custo(
                    db_path=db_path,
                    registro={
                        "empresa": row_ed["empresa"],
                        "sigla_grupo": r_orig["sigla_grupo"],
                        "sigla_cod_interno": row_ed["sigla_cod_interno"],
                        "cod_interno": row_ed["cod_interno"],
                        "cod_numerico": row_ed["cod_numerico"],
                        "descricao": row_ed["descricao"],
                        "site": row_ed["site"],
                        "departamento": row_ed["departamento"],
                        "setor": row_ed["setor"],
                        "secao": row_ed["secao"],
                        "ativo": row_ed["ativo"],
                    },
                    cc_id=int(row_ed["id"]),
                )
                if ok:
                    alterados += 1
                else:
                    erros.append(msg)

        if erros:
            for e in erros:
                st.error(e)
        if alterados > 0:
            st.success(f"{alterados} centro(s) de custo atualizado(s) no banco.")
            st.rerun()
        elif not erros:
            st.info("Nenhuma alteração detectada na grade.")