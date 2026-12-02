import sqlite3
from pathlib import Path
import pandas as pd

DB_PATH = Path("financeiro_rateio.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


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
        """)


def obter_ou_criar_empresa(nome: str) -> int:
    nome_limpo = nome.strip().upper()
    with get_connection() as conn:
        cur = conn.execute("SELECT id FROM empresas WHERE nome = ?", (nome_limpo,))
        row = cur.fetchone()
        if row:
            return row[0]
        cur = conn.execute("INSERT INTO empresas (nome) VALUES (?)", (nome_limpo,))
        return cur.lastrowid


def listar_empresas() -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query("SELECT id, nome FROM empresas ORDER BY nome", conn)


def inserir_lancamentos(empresa_id: int, df: pd.DataFrame, nome_arquivo: str):
    registros = df.copy()
    registros["empresa_id"] = empresa_id
    registros["arquivo_origem"] = nome_arquivo
    cols = [
        "empresa_id", "data", "ano", "mes", "ano_mes",
        "favorecido", "historico", "centro_custo",
        "categoria", "subcategoria", "debito", "credito", "arquivo_origem"
    ]
    with get_connection() as conn:
        registros[cols].to_sql("lancamentos", conn, if_exists="append", index=False)


def buscar_lancamentos(empresa_id: int) -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query(
            """
            SELECT l.*, e.nome AS empresa
              FROM lancamentos l
              JOIN empresas e ON e.id = l.empresa_id
             WHERE l.empresa_id = ?
             ORDER BY l.data, l.id
            """,
            conn,
            params=(empresa_id,)
        )


def buscar_todos_lancamentos() -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query(
            """
            SELECT l.*, e.nome AS empresa
              FROM lancamentos l
              JOIN empresas e ON e.id = l.empresa_id
             ORDER BY e.nome, l.data, l.id
            """,
            conn
        )


def atualizar_categorias_lote(df_editado: pd.DataFrame):
    with get_connection() as conn:
        for _, row in df_editado.iterrows():
            cat = str(row["categoria"]).strip().upper() if pd.notna(row["categoria"]) else ""
            sub = str(row["subcategoria"]).strip().upper() if pd.notna(row["subcategoria"]) else ""
            conn.execute(
                """
                UPDATE lancamentos
                   SET categoria = ?, subcategoria = ?
                 WHERE id = ?
                """,
                (cat if cat else None, sub if sub else None, int(row["id"]))
            )


def limpar_dados_empresa(empresa_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM lancamentos WHERE empresa_id = ?", (empresa_id,))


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


def buscar_config_previsao(empresa_id: int) -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query(
            "SELECT categoria, subcategoria, metodo, fator_ajuste FROM config_previsao WHERE empresa_id = ?",
            conn,
            params=(empresa_id,)
        )