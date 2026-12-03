import sqlite3
from pathlib import Path
import pandas as pd
from centro_custo_cadastro import init_tabela_centros_custo
from rateio_servicos import RateioService

DB_PATH = Path("financeiro_rateio.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


rateio_service = RateioService(get_connection)


def _garantir_colunas_lancamentos(conn: sqlite3.Connection):
    colunas_info = conn.execute("PRAGMA table_info(lancamentos)").fetchall()
    existentes = {info[1].lower() for info in colunas_info}

    colunas_esperadas = {
        "favorecido": "TEXT",
        "historico": "TEXT",
        "centro_custo": "TEXT",
        "categoria": "TEXT",
        "subcategoria": "TEXT",
        "debito": "REAL DEFAULT 0.0",
        "credito": "REAL DEFAULT 0.0",
        "arquivo_origem": "TEXT",
        "importado_em": "TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
        "parent_id": "INTEGER DEFAULT NULL",
        "status_rateio": "TEXT NOT NULL DEFAULT 'NORMAL'",
        "origem_rateio": "TEXT DEFAULT NULL",
    }

    for nome_col, tipo_sql in colunas_esperadas.items():
        if nome_col not in existentes:
            conn.execute(f"ALTER TABLE lancamentos ADD COLUMN {nome_col} {tipo_sql};")


def init_db():
    with get_connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS empresas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL UNIQUE,
            criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS lancamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            empresa_id INTEGER NOT NULL,
            data DATE NOT NULL,
            ano INTEGER NOT NULL,
            mes INTEGER NOT NULL,
            ano_mes TEXT NOT NULL,
            favorecido TEXT,
            historico TEXT,
            centro_custo TEXT,
            categoria TEXT,
            subcategoria TEXT,
            debito REAL DEFAULT 0.0,
            credito REAL DEFAULT 0.0,
            arquivo_origem TEXT,
            importado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            parent_id INTEGER DEFAULT NULL,
            status_rateio TEXT NOT NULL DEFAULT 'NORMAL',
            origem_rateio TEXT DEFAULT NULL,
            FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS config_previsao (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            empresa_id INTEGER NOT NULL,
            categoria TEXT NOT NULL,
            subcategoria TEXT NOT NULL,
            metodo TEXT NOT NULL DEFAULT 'Média',
            fator_ajuste REAL DEFAULT 1.0,
            UNIQUE(empresa_id, categoria, subcategoria),
            FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS regras_centro_custo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            empresa_id INTEGER NOT NULL,
            cc_origem TEXT NOT NULL DEFAULT '',
            favorecido TEXT NOT NULL DEFAULT '',
            historico TEXT NOT NULL DEFAULT '',
            novo_centro_custo TEXT NOT NULL,
            ativo INTEGER NOT NULL DEFAULT 1,
            criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            atualizado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(empresa_id, cc_origem, favorecido, historico),
            FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE CASCADE
        );
        """)
        _garantir_colunas_lancamentos(conn)
        rateio_service.inicializar_tabelas(conn)
        conn.commit()
    init_tabela_centros_custo(str(DB_PATH))


def obter_ou_criar_empresa(nome: str) -> int:
    nome_limpo = nome.strip().upper()
    with get_connection() as conn:
        cur = conn.execute("SELECT id FROM empresas WHERE nome = ?", (nome_limpo,))
        row = cur.fetchone()
        if row:
            return row[0]
        cur = conn.execute("INSERT INTO empresas (nome) VALUES (?)", (nome_limpo,))
        conn.commit()
        return cur.lastrowid


def listar_empresas() -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query("SELECT id, nome FROM empresas ORDER BY nome", conn)


def inserir_lancamentos(empresa_id: int, df: pd.DataFrame, nome_arquivo: str) -> int:
    if df.empty:
        return 0

    registros = df.copy()
    registros["empresa_id"] = int(empresa_id)
    registros["arquivo_origem"] = str(nome_arquivo)
    registros["parent_id"] = None
    registros["status_rateio"] = "NORMAL"
    registros["origem_rateio"] = None

    cols = [
        "empresa_id", "data", "ano", "mes", "ano_mes",
        "favorecido", "historico", "centro_custo",
        "categoria", "subcategoria", "debito", "credito", "arquivo_origem",
        "parent_id", "status_rateio", "origem_rateio"
    ]

    for col in cols:
        if col not in registros.columns:
            if col in ("debito", "credito"):
                registros[col] = 0.0
            elif col == "status_rateio":
                registros[col] = "NORMAL"
            else:
                registros[col] = None

    for col_txt in ["favorecido", "historico", "centro_custo", "categoria", "subcategoria"]:
        registros[col_txt] = registros[col_txt].apply(
            lambda x: " ".join(str(x).strip().upper().split())
            if pd.notna(x) and str(x).strip().lower() not in ("", "nan", "none", "null")
            else None
        )

    for col_num in ["debito", "credito"]:
        registros[col_num] = pd.to_numeric(registros[col_num], errors="coerce").fillna(0.0)

    with get_connection() as conn:
        _garantir_colunas_lancamentos(conn)
        rateio_service.inicializar_tabelas(conn)
        registros[cols].to_sql("lancamentos", conn, if_exists="append", index=False)
        qtd_rateados_auto = rateio_service.aplicar_rateios_aprendidos_na_empresa(conn, int(empresa_id))
        conn.commit()

    return qtd_rateados_auto


def buscar_lancamentos(empresa_id: int, incluir_rateados_pai: bool = False) -> pd.DataFrame:
    filtro_pai = "" if incluir_rateados_pai else "AND COALESCE(l.status_rateio, 'NORMAL') != 'RATEADO_PAI'"
    with get_connection() as conn:
        return pd.read_sql_query(
            f"""
            SELECT l.*, e.nome AS empresa
              FROM lancamentos l
              JOIN empresas e ON e.id = l.empresa_id
             WHERE l.empresa_id = ? {filtro_pai}
             ORDER BY l.data, l.id
            """,
            conn,
            params=(empresa_id,)
        )


def buscar_todos_lancamentos(incluir_rateados_pai: bool = False) -> pd.DataFrame:
    filtro_pai = "" if incluir_rateados_pai else "WHERE COALESCE(l.status_rateio, 'NORMAL') != 'RATEADO_PAI'"
    with get_connection() as conn:
        return pd.read_sql_query(
            f"""
            SELECT l.*, e.nome AS empresa
              FROM lancamentos l
              JOIN empresas e ON e.id = l.empresa_id
             {filtro_pai}
             ORDER BY e.nome, l.data, l.id
            """,
            conn
        )


def buscar_centros_custo_validos() -> pd.DataFrame:
    """Retorna os centros de custo cadastrados adaptando-se às colunas existentes na tabela."""
    with get_connection() as conn:
        tabelas = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='centros_custo'"
            ).fetchall()
        }
        if "centros_custo" not in tabelas:
            return pd.DataFrame(columns=["codigo", "nome", "departamento", "setor", "ativo"])

        colunas_info = conn.execute("PRAGMA table_info(centros_custo)").fetchall()
        colunas_existentes = {info[1].lower(): info[1] for info in colunas_info}

        if not colunas_existentes:
            return pd.DataFrame(columns=["codigo", "nome", "departamento", "setor", "ativo"])

        df_raw = pd.read_sql_query("SELECT * FROM centros_custo", conn)

    def _col(candidatos, padrao=None):
        for cand in candidatos:
            if cand.lower() in colunas_existentes:
                return df_raw[colunas_existentes[cand.lower()]]
        return pd.Series([padrao] * len(df_raw), index=df_raw.index)

    col_codigo = _col(["codigo", "cod", "id_cc", "centro_custo_codigo"], "")
    col_nome = _col(["nome", "descricao", "descrição", "centro_custo", "cc"], "")
    col_depto = _col(["departamento", "depto", "area", "área"], "")
    col_setor = _col(["setor", "secao", "seção"], "")

    if "ativo" in colunas_existentes:
        col_ativo = pd.to_numeric(df_raw[colunas_existentes["ativo"]], errors="coerce").fillna(1).astype(int)
    elif "status" in colunas_existentes:
        status_str = df_raw[colunas_existentes["status"]].astype(str).str.strip().str.upper()
        col_ativo = (~status_str.isin(["INATIVO", "0", "FALSE", "NÃO", "NAO"])).astype(int)
    else:
        col_ativo = pd.Series([1] * len(df_raw), index=df_raw.index)

    nome_final = col_nome.fillna("").astype(str).str.strip()
    codigo_final = col_codigo.fillna("").astype(str).str.strip()
    nome_final = nome_final.where(nome_final != "", codigo_final)
    codigo_final = codigo_final.where(codigo_final != "", nome_final)

    df_norm = pd.DataFrame({
        "codigo": codigo_final,
        "nome": nome_final,
        "departamento": col_depto.fillna("").astype(str).str.strip(),
        "setor": col_setor.fillna("").astype(str).str.strip(),
        "ativo": col_ativo,
    })

    df_norm = df_norm[(df_norm["codigo"] != "") | (df_norm["nome"] != "")].reset_index(drop=True)
    if not df_norm.empty:
        df_norm = df_norm.sort_values(["codigo", "nome"]).reset_index(drop=True)
    return df_norm


def atualizar_pendencias_lote(df_editado: pd.DataFrame):
    """Atualiza categoria, subcategoria e (se presente) centro_custo em lote."""
    if df_editado.empty:
        return

    tem_cc = "centro_custo" in df_editado.columns

    with get_connection() as conn:
        for _, row in df_editado.iterrows():
            cat = (
                str(row["categoria"]).strip().upper()
                if "categoria" in df_editado.columns and pd.notna(row["categoria"])
                else ""
            )
            sub = (
                str(row["subcategoria"]).strip().upper()
                if "subcategoria" in df_editado.columns and pd.notna(row["subcategoria"])
                else ""
            )

            if tem_cc:
                cc = str(row["centro_custo"]).strip().upper() if pd.notna(row["centro_custo"]) else ""
                conn.execute(
                    """
                    UPDATE lancamentos
                       SET categoria = ?,
                           subcategoria = ?,
                           centro_custo = ?
                     WHERE id = ?
                    """,
                    (cat if cat else None, sub if sub else None, cc if cc else None, int(row["id"]))
                )
            else:
                conn.execute(
                    """
                    UPDATE lancamentos
                       SET categoria = ?,
                           subcategoria = ?
                     WHERE id = ?
                    """,
                    (cat if cat else None, sub if sub else None, int(row["id"]))
                )
        conn.commit()


def atualizar_categorias_lote(df_editado: pd.DataFrame):
    atualizar_pendencias_lote(df_editado)


def limpar_dados_empresa(empresa_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM lancamentos WHERE empresa_id = ?", (empresa_id,))
        conn.commit()


def salvar_config_previsao(empresa_id: int, df_config: pd.DataFrame):
    with get_connection() as conn:
        for _, row in df_config.iterrows():
            conn.execute(
                """
                INSERT INTO config_previsao (empresa_id, categoria, subcategoria, metodo, fator_ajuste)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(empresa_id, categoria, subcategoria)
                DO UPDATE SET metodo = excluded.metodo, fator_ajuste = excluded.fator_ajuste
                """,
                (
                    empresa_id,
                    row["categoria"],
                    row["subcategoria"],
                    row["metodo"],
                    float(row.get("fator_ajuste", 1.0))
                )
            )
        conn.commit()


def buscar_config_previsao(empresa_id: int) -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query(
            "SELECT categoria, subcategoria, metodo, fator_ajuste FROM config_previsao WHERE empresa_id = ?",
            conn,
            params=(empresa_id,)
        )


def _norm_cc_regra(val: object, vazio_token: str = "<VAZIO>") -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return vazio_token
    s = " ".join(str(val).strip().upper().split())
    if s in ("", "NAN", "NONE", "NULL"):
        return vazio_token
    return s


def salvar_regras_centro_custo(
    empresa_id: int,
    regras: list[dict],
    aplicar_nos_lancamentos_atuais: bool = True
) -> int:
    """Salva ou atualiza regras automáticas de Centro de Custo e opcionalmente aplica nos lançamentos atuais."""
    if not regras:
        return 0

    salvos = 0
    with get_connection() as conn:
        cur = conn.cursor()
        for r in regras:
            cc_orig = _norm_cc_regra(r.get("cc_origem"), vazio_token="<VAZIO>")
            fav = _norm_cc_regra(r.get("favorecido"), vazio_token="")
            hist = _norm_cc_regra(r.get("historico"), vazio_token="")
            novo_cc = _norm_cc_regra(r.get("novo_centro_custo"), vazio_token="")
            if not novo_cc:
                continue

            cur.execute(
                """
                INSERT INTO regras_centro_custo (
                    empresa_id, cc_origem, favorecido, historico, novo_centro_custo, ativo, atualizado_em
                ) VALUES (?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
                ON CONFLICT(empresa_id, cc_origem, favorecido, historico)
                DO UPDATE SET
                    novo_centro_custo = excluded.novo_centro_custo,
                    ativo = 1,
                    atualizado_em = CURRENT_TIMESTAMP
                """,
                (int(empresa_id), cc_orig, fav, hist, novo_cc)
            )
            salvos += 1

        if aplicar_nos_lancamentos_atuais:
            conn.commit()
            aplicar_regras_centro_custo_empresa(int(empresa_id))
        else:
            conn.commit()

    return salvos


def listar_regras_centro_custo(empresa_id: int | None = None) -> pd.DataFrame:
    """Lista regras de Centro de Custo cadastradas, com nome da empresa."""
    with get_connection() as conn:
        if empresa_id is not None:
            return pd.read_sql_query(
                """
                SELECT r.id, r.empresa_id, e.nome AS empresa,
                       r.cc_origem, r.favorecido, r.historico,
                       r.novo_centro_custo, r.ativo, r.atualizado_em
                  FROM regras_centro_custo r
                  JOIN empresas e ON e.id = r.empresa_id
                 WHERE r.empresa_id = ? AND r.ativo = 1
                 ORDER BY e.nome, r.cc_origem, r.favorecido, r.historico, r.id
                """,
                conn,
                params=(int(empresa_id),)
            )
        return pd.read_sql_query(
            """
            SELECT r.id, r.empresa_id, e.nome AS empresa,
                   r.cc_origem, r.favorecido, r.historico,
                   r.novo_centro_custo, r.ativo, r.atualizado_em
              FROM regras_centro_custo r
              JOIN empresas e ON e.id = r.empresa_id
             WHERE r.ativo = 1
             ORDER BY e.nome, r.cc_origem, r.favorecido, r.historico, r.id
            """,
            conn
        )


def excluir_regra_centro_custo(regra_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM regras_centro_custo WHERE id = ?", (int(regra_id),))
        conn.commit()


def _obter_chaves_cc_validas_empresa(conn: sqlite3.Connection, empresa_nome: str) -> set[str]:
    tabelas = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='centros_custo'"
        ).fetchall()
    }
    if "centros_custo" not in tabelas:
        return set()

    colunas = {info[1].lower() for info in conn.execute("PRAGMA table_info(centros_custo)").fetchall()}
    filtro_ativo = " AND COALESCE(ativo, 1) = 1" if "ativo" in colunas else ""

    rows = conn.execute(
        f"""
        SELECT UPPER(TRIM(empresa)), UPPER(TRIM(COALESCE(sigla_cod_interno, ''))), UPPER(TRIM(COALESCE(cod_interno, '')))
          FROM centros_custo
         WHERE 1=1 {filtro_ativo}
        """
    ).fetchall()

    por_emp: dict[str, set[str]] = {}
    todas: set[str] = set()
    for emp_r, sigla_r, cod_r in rows:
        emp_k = (emp_r or "").strip().upper()
        por_emp.setdefault(emp_k, set())
        for c in (sigla_r, cod_r):
            if c:
                por_emp[emp_k].add(c)
                todas.add(c)

    emp_up = (empresa_nome or "").strip().upper()
    return por_emp.get(emp_up) or todas


def aplicar_regras_centro_custo_empresa(empresa_id: int) -> int:
    """
    Aplica as regras ativas de Centro de Custo para os lançamentos da empresa.
    Regras mais específicas (com favorecido/histórico) têm prioridade sobre regras genéricas.
    Só sobrescreve quando o CC atual está vazio/nulo ou fora da base oficial válida da empresa.
    """
    with get_connection() as conn:
        emp_row = conn.execute("SELECT nome FROM empresas WHERE id = ?", (int(empresa_id),)).fetchone()
        if not emp_row:
            return 0
        emp_nome = emp_row[0]

        regras_df = pd.read_sql_query(
            """
            SELECT cc_origem, favorecido, historico, novo_centro_custo
              FROM regras_centro_custo
             WHERE empresa_id = ? AND ativo = 1
            """,
            conn,
            params=(int(empresa_id),)
        )
        if regras_df.empty:
            return 0

        lanc_df = pd.read_sql_query(
            """
            SELECT id, favorecido, historico, centro_custo
              FROM lancamentos
             WHERE empresa_id = ? AND COALESCE(status_rateio, 'NORMAL') != 'RATEADO_PAI'
            """,
            conn,
            params=(int(empresa_id),)
        )
        if lanc_df.empty:
            return 0

        chaves_validas = _obter_chaves_cc_validas_empresa(conn, emp_nome)

        def _especificidade(r):
            score = 0
            if str(r["favorecido"] or "").strip():
                score += 2
            if str(r["historico"] or "").strip():
                score += 2
            if str(r["cc_origem"] or "").strip() not in ("", "<VAZIO>"):
                score += 1
            return score

        regras_df["_spec"] = regras_df.apply(_especificidade, axis=1)
        regras_df = regras_df.sort_values("_spec", ascending=False).reset_index(drop=True)

        atualizados = 0
        for _, lrow in lanc_df.iterrows():
            cc_atual_raw = lrow["centro_custo"]
            cc_atual_norm = _norm_cc_regra(cc_atual_raw, vazio_token="<VAZIO>")
            cc_atual_limpo = "" if cc_atual_norm == "<VAZIO>" else cc_atual_norm

            if chaves_validas and cc_atual_limpo in chaves_validas:
                continue

            fav_l = _norm_cc_regra(lrow["favorecido"], vazio_token="")
            hist_l = _norm_cc_regra(lrow["historico"], vazio_token="")

            for _, r in regras_df.iterrows():
                r_cc_orig = _norm_cc_regra(r["cc_origem"], vazio_token="<VAZIO>")
                r_fav = _norm_cc_regra(r["favorecido"], vazio_token="")
                r_hist = _norm_cc_regra(r["historico"], vazio_token="")
                novo_cc = _norm_cc_regra(r["novo_centro_custo"], vazio_token="")

                if not novo_cc:
                    continue
                if chaves_validas and novo_cc not in chaves_validas:
                    continue

                if r_cc_orig and cc_atual_norm != r_cc_orig:
                    continue
                if r_fav and fav_l != r_fav:
                    continue
                if r_hist and r_hist not in hist_l:
                    continue

                conn.execute(
                    "UPDATE lancamentos SET centro_custo = ? WHERE id = ?",
                    (novo_cc, int(lrow["id"]))
                )
                atualizados += 1
                break

        conn.commit()
    return atualizados