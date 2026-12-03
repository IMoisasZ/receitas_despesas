import re
import sqlite3
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable, Dict, List, Optional, Tuple


class RateioService:
    """Serviço de rateios fixos e manuais (com memória automática) em percentual (%)."""

    def __init__(self, conn_factory: Callable[[], sqlite3.Connection]) -> None:
        self._conn_factory = conn_factory

    def inicializar_tabelas(self, conn: Optional[sqlite3.Connection] = None) -> None:
        """Cria tabelas de rateios e garante colunas de rastreabilidade em lancamentos."""
        own_conn = conn is None
        c = conn if conn is not None else self._conn_factory()
        try:
            cur = c.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS rateios_fixos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empresa_id INTEGER,
                    nome TEXT NOT NULL,
                    descricao TEXT NOT NULL DEFAULT '',
                    ativo INTEGER NOT NULL DEFAULT 1,
                    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS rateios_fixos_itens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rateio_fixo_id INTEGER NOT NULL,
                    centro_custo TEXT NOT NULL,
                    categoria TEXT NOT NULL DEFAULT '',
                    subcategoria TEXT NOT NULL DEFAULT '',
                    percentual REAL NOT NULL,
                    FOREIGN KEY (rateio_fixo_id) REFERENCES rateios_fixos(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS rateios_aprendidos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empresa_id INTEGER,
                    chave_match TEXT NOT NULL,
                    chave_estrutural TEXT NOT NULL DEFAULT '',
                    favorecido_original TEXT NOT NULL DEFAULT '',
                    historico_original TEXT NOT NULL DEFAULT '',
                    atualizado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (empresa_id) REFERENCES empresas(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS rateios_aprendidos_itens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rateio_aprendido_id INTEGER NOT NULL,
                    centro_custo TEXT NOT NULL,
                    categoria TEXT NOT NULL DEFAULT '',
                    subcategoria TEXT NOT NULL DEFAULT '',
                    percentual REAL NOT NULL,
                    FOREIGN KEY (rateio_aprendido_id) REFERENCES rateios_aprendidos(id) ON DELETE CASCADE
                );
                """
            )

            cols_lanc = {info[1].lower() for info in cur.execute("PRAGMA table_info(lancamentos)").fetchall()}
            if "parent_id" not in cols_lanc:
                cur.execute("ALTER TABLE lancamentos ADD COLUMN parent_id INTEGER DEFAULT NULL;")
            if "status_rateio" not in cols_lanc:
                cur.execute("ALTER TABLE lancamentos ADD COLUMN status_rateio TEXT NOT NULL DEFAULT 'NORMAL';")
            if "origem_rateio" not in cols_lanc:
                cur.execute("ALTER TABLE lancamentos ADD COLUMN origem_rateio TEXT DEFAULT NULL;")

            cols_rf_itens = {
                info[1].lower() for info in cur.execute("PRAGMA table_info(rateios_fixos_itens)").fetchall()
            }
            if "subcategoria" not in cols_rf_itens:
                cur.execute("ALTER TABLE rateios_fixos_itens ADD COLUMN subcategoria TEXT NOT NULL DEFAULT '';")

            cols_ra_itens = {
                info[1].lower() for info in cur.execute("PRAGMA table_info(rateios_aprendidos_itens)").fetchall()
            }
            if "subcategoria" not in cols_ra_itens:
                cur.execute("ALTER TABLE rateios_aprendidos_itens ADD COLUMN subcategoria TEXT NOT NULL DEFAULT '';")

            cols_ra = {
                info[1].lower() for info in cur.execute("PRAGMA table_info(rateios_aprendidos)").fetchall()
            }
            if "chave_estrutural" not in cols_ra:
                cur.execute("ALTER TABLE rateios_aprendidos ADD COLUMN chave_estrutural TEXT NOT NULL DEFAULT '';")

            cur.execute("CREATE INDEX IF NOT EXISTS idx_lanc_parent_id ON lancamentos(parent_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_lanc_status_rateio ON lancamentos(status_rateio);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_ra_chave_match ON rateios_aprendidos(chave_match);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_ra_chave_estrut ON rateios_aprendidos(chave_estrutural);")

            if own_conn:
                c.commit()
        except Exception:
            if own_conn:
                c.rollback()
            raise
        finally:
            if own_conn:
                c.close()

    @staticmethod
    def normalizar_texto(texto: Optional[str]) -> str:
        if texto is None:
            return ""
        s = str(texto).strip()
        if not s or s.lower() in ("nan", "none", "null"):
            return ""
        sem_acento = unicodedata.normalize("NFKD", s).encode("ASCII", "ignore").decode("utf-8")
        maiusculo = sem_acento.upper().strip()
        apenas_alfanum = re.sub(r"[^A-Z0-9\s]", " ", maiusculo)
        return re.sub(r"\s+", " ", apenas_alfanum).strip()

    @classmethod
    def gerar_chaves_match(
        cls, favorecido: Optional[str], historico: Optional[str]
    ) -> Tuple[str, str]:
        fav_limpo = cls.normalizar_texto(favorecido)
        hist_limpo = cls.normalizar_texto(historico)

        chave_exata = f"{fav_limpo}|{hist_limpo}"

        hist_sem_numeros = re.sub(r"\b\d+\b", " ", hist_limpo)
        hist_sem_numeros = re.sub(r"\s+", " ", hist_sem_numeros).strip()
        chave_estrutural = f"{fav_limpo}|{hist_sem_numeros}"

        return chave_exata, chave_estrutural

    @staticmethod
    def _dividir_valor_decimal(valor_total: float, percentuais: List[Decimal]) -> List[float]:
        """Divide um valor monetário pelos percentuais fechando exatamente no total (ajuste na última linha)."""
        total_dec = Decimal(str(valor_total)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        acumulado = Decimal("0.00")
        partes: List[float] = []

        for idx, pct in enumerate(percentuais):
            if idx == len(percentuais) - 1:
                val = total_dec - acumulado
            else:
                val = (total_dec * pct / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                acumulado += val
            partes.append(float(val))

        return partes

    @classmethod
    def calcular_linhas_rateio(
        cls,
        debito_total: float,
        credito_total: float,
        itens_rateio: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Valida soma em 100% e calcula débito e crédito rateados para cada linha."""
        if not itens_rateio:
            raise ValueError("Informe ao menos uma linha para o rateio.")

        itens_validos: List[Dict[str, Any]] = []
        for item in itens_rateio:
            cc = str(item.get("centro_custo") or "").strip().upper()
            pct_raw = item.get("percentual")
            if pct_raw is None or str(pct_raw).strip() == "":
                continue
            pct = Decimal(str(pct_raw))
            if pct <= Decimal("0"):
                continue
            if not cc:
                raise ValueError("Todo item de rateio com percentual maior que 0% deve informar o Centro de Custo.")
            itens_validos.append(
                {
                    "centro_custo": cc,
                    "categoria": str(item.get("categoria") or "").strip().upper(),
                    "subcategoria": str(item.get("subcategoria") or "").strip().upper(),
                    "percentual": pct,
                }
            )

        if not itens_validos:
            raise ValueError("Nenhum item válido com percentual maior que 0% foi informado.")

        soma_pct = sum(item["percentual"] for item in itens_validos)
        if abs(soma_pct - Decimal("100.00")) > Decimal("0.01"):
            raise ValueError(
                f"A soma dos percentuais do rateio deve ser 100,00%. Soma atual: {soma_pct:.2f}%"
            )

        lista_pct = [item["percentual"] for item in itens_validos]
        debitos_calc = cls._dividir_valor_decimal(float(debito_total or 0.0), lista_pct)
        creditos_calc = cls._dividir_valor_decimal(float(credito_total or 0.0), lista_pct)

        linhas_calculadas: List[Dict[str, Any]] = []
        for idx, item in enumerate(itens_validos):
            linhas_calculadas.append(
                {
                    "centro_custo": item["centro_custo"],
                    "categoria": item["categoria"],
                    "subcategoria": item["subcategoria"],
                    "percentual": float(item["percentual"]),
                    "debito": debitos_calc[idx],
                    "credito": creditos_calc[idx],
                }
            )

        return linhas_calculadas

    def criar_rateio_fixo(
        self,
        nome: str,
        itens: List[Dict[str, Any]],
        descricao: str = "",
        empresa_id: Optional[int] = None,
    ) -> int:
        nome_limpo = " ".join(str(nome or "").strip().upper().split())
        if not nome_limpo:
            raise ValueError("Informe o nome do rateio fixo.")

        self.calcular_linhas_rateio(debito_total=100.0, credito_total=0.0, itens_rateio=itens)

        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO rateios_fixos (empresa_id, nome, descricao, ativo)
                VALUES (?, ?, ?, 1)
                """,
                (int(empresa_id) if empresa_id is not None else None, nome_limpo, str(descricao or "").strip()),
            )
            rateio_id = int(cur.lastrowid)

            for item in itens:
                pct = Decimal(str(item.get("percentual") or 0))
                if pct <= Decimal("0"):
                    continue
                cur.execute(
                    """
                    INSERT INTO rateios_fixos_itens (
                        rateio_fixo_id, centro_custo, categoria, subcategoria, percentual
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        rateio_id,
                        str(item.get("centro_custo") or "").strip().upper(),
                        str(item.get("categoria") or "").strip().upper(),
                        str(item.get("subcategoria") or "").strip().upper(),
                        float(pct),
                    ),
                )
            conn.commit()
            return rateio_id

    def listar_rateios_fixos(self, empresa_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            if empresa_id is not None:
                cur.execute(
                    """
                    SELECT rf.id, rf.empresa_id, e.nome AS empresa, rf.nome, rf.descricao, rf.ativo, rf.criado_em
                      FROM rateios_fixos rf
                      LEFT JOIN empresas e ON e.id = rf.empresa_id
                     WHERE rf.ativo = 1 AND (rf.empresa_id = ? OR rf.empresa_id IS NULL)
                     ORDER BY rf.nome ASC, rf.id ASC
                    """,
                    (int(empresa_id),),
                )
            else:
                cur.execute(
                    """
                    SELECT rf.id, rf.empresa_id, e.nome AS empresa, rf.nome, rf.descricao, rf.ativo, rf.criado_em
                      FROM rateios_fixos rf
                      LEFT JOIN empresas e ON e.id = rf.empresa_id
                     WHERE rf.ativo = 1
                     ORDER BY rf.nome ASC, rf.id ASC
                    """
                )

            cabecalhos = [dict(r) for r in cur.fetchall()]
            for cab in cabecalhos:
                cur.execute(
                    """
                    SELECT id, centro_custo, categoria, subcategoria, percentual
                      FROM rateios_fixos_itens
                     WHERE rateio_fixo_id = ?
                     ORDER BY id ASC
                    """,
                    (cab["id"],),
                )
                cab["itens"] = [dict(i) for i in cur.fetchall()]

            return cabecalhos

    def excluir_rateio_fixo(self, rateio_fixo_id: int) -> None:
        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.execute("DELETE FROM rateios_fixos WHERE id = ?", (int(rateio_fixo_id),))
            conn.commit()

    def buscar_rateio_aprendido(
        self,
        favorecido: Optional[str],
        historico: Optional[str],
        empresa_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        chave_exata, chave_estrutural = self.gerar_chaves_match(favorecido, historico)
        if not chave_exata or chave_exata == "|":
            return None

        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            regra = None
            tipo_match = ""

            if empresa_id is not None:
                cur.execute(
                    """
                    SELECT * FROM rateios_aprendidos
                     WHERE chave_match = ? AND (empresa_id = ? OR empresa_id IS NULL)
                     ORDER BY CASE WHEN empresa_id = ? THEN 0 ELSE 1 END, atualizado_em DESC
                     LIMIT 1
                    """,
                    (chave_exata, int(empresa_id), int(empresa_id)),
                )
                regra = cur.fetchone()
                if regra is not None:
                    tipo_match = "EXATO"

            if regra is None:
                cur.execute(
                    """
                    SELECT * FROM rateios_aprendidos
                     WHERE chave_match = ?
                     ORDER BY atualizado_em DESC
                     LIMIT 1
                    """,
                    (chave_exata,),
                )
                regra = cur.fetchone()
                if regra is not None:
                    tipo_match = "EXATO"

            if regra is None and chave_estrutural and not chave_estrutural.endswith("|"):
                if empresa_id is not None:
                    cur.execute(
                        """
                        SELECT * FROM rateios_aprendidos
                         WHERE chave_estrutural = ? AND (empresa_id = ? OR empresa_id IS NULL)
                         ORDER BY CASE WHEN empresa_id = ? THEN 0 ELSE 1 END, atualizado_em DESC
                         LIMIT 1
                        """,
                        (chave_estrutural, int(empresa_id), int(empresa_id)),
                    )
                    regra = cur.fetchone()
                    if regra is not None:
                        tipo_match = "ESTRUTURAL"

                if regra is None:
                    cur.execute(
                        """
                        SELECT * FROM rateios_aprendidos
                         WHERE chave_estrutural = ?
                         ORDER BY atualizado_em DESC
                         LIMIT 1
                        """,
                        (chave_estrutural,),
                    )
                    regra = cur.fetchone()
                    if regra is not None:
                        tipo_match = "ESTRUTURAL"

            if regra is None:
                return None

            cur.execute(
                """
                SELECT centro_custo, categoria, subcategoria, percentual
                  FROM rateios_aprendidos_itens
                 WHERE rateio_aprendido_id = ?
                 ORDER BY id ASC
                """,
                (regra["id"],),
            )
            itens = [dict(i) for i in cur.fetchall()]
            if not itens:
                return None

            resultado = dict(regra)
            resultado["tipo_match"] = tipo_match
            resultado["itens"] = itens
            return resultado

    def salvar_rateio_aprendido(
        self,
        favorecido: Optional[str],
        historico: Optional[str],
        itens: List[Dict[str, Any]],
        empresa_id: Optional[int] = None,
    ) -> int:
        self.calcular_linhas_rateio(debito_total=100.0, credito_total=0.0, itens_rateio=itens)
        chave_exata, chave_estrutural = self.gerar_chaves_match(favorecido, historico)

        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            if empresa_id is not None:
                cur.execute(
                    "SELECT id FROM rateios_aprendidos WHERE chave_match = ? AND empresa_id = ?",
                    (chave_exata, int(empresa_id)),
                )
            else:
                cur.execute(
                    "SELECT id FROM rateios_aprendidos WHERE chave_match = ? AND empresa_id IS NULL",
                    (chave_exata,),
                )
            existente = cur.fetchone()

            if existente:
                rateio_id = int(existente["id"])
                cur.execute(
                    """
                    UPDATE rateios_aprendidos
                       SET chave_estrutural = ?,
                           favorecido_original = ?,
                           historico_original = ?,
                           atualizado_em = CURRENT_TIMESTAMP
                     WHERE id = ?
                    """,
                    (
                        chave_estrutural,
                        str(favorecido or "").strip().upper(),
                        str(historico or "").strip().upper(),
                        rateio_id,
                    ),
                )
                cur.execute(
                    "DELETE FROM rateios_aprendidos_itens WHERE rateio_aprendido_id = ?",
                    (rateio_id,),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO rateios_aprendidos (
                        empresa_id, chave_match, chave_estrutural, favorecido_original, historico_original
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        int(empresa_id) if empresa_id is not None else None,
                        chave_exata,
                        chave_estrutural,
                        str(favorecido or "").strip().upper(),
                        str(historico or "").strip().upper(),
                    ),
                )
                rateio_id = int(cur.lastrowid)

            for item in itens:
                pct = Decimal(str(item.get("percentual") or 0))
                if pct <= Decimal("0"):
                    continue
                cur.execute(
                    """
                    INSERT INTO rateios_aprendidos_itens (
                        rateio_aprendido_id, centro_custo, categoria, subcategoria, percentual
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        rateio_id,
                        str(item.get("centro_custo") or "").strip().upper(),
                        str(item.get("categoria") or "").strip().upper(),
                        str(item.get("subcategoria") or "").strip().upper(),
                        float(pct),
                    ),
                )

            conn.commit()
            return rateio_id

    def listar_rateios_aprendidos(self, empresa_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            if empresa_id is not None:
                cur.execute(
                    """
                    SELECT ra.*, e.nome AS empresa
                      FROM rateios_aprendidos ra
                      LEFT JOIN empresas e ON e.id = ra.empresa_id
                     WHERE ra.empresa_id = ? OR ra.empresa_id IS NULL
                     ORDER BY ra.atualizado_em DESC, ra.id DESC
                    """,
                    (int(empresa_id),),
                )
            else:
                cur.execute(
                    """
                    SELECT ra.*, e.nome AS empresa
                      FROM rateios_aprendidos ra
                      LEFT JOIN empresas e ON e.id = ra.empresa_id
                     ORDER BY ra.atualizado_em DESC, ra.id DESC
                    """
                )
            regras = [dict(r) for r in cur.fetchall()]
            for reg in regras:
                cur.execute(
                    """
                    SELECT centro_custo, categoria, subcategoria, percentual
                      FROM rateios_aprendidos_itens
                     WHERE rateio_aprendido_id = ?
                     ORDER BY id ASC
                    """,
                    (reg["id"],),
                )
                reg["itens"] = [dict(i) for i in cur.fetchall()]
            return regras

    def excluir_rateio_aprendido(self, rateio_aprendido_id: int) -> None:
        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.execute("DELETE FROM rateios_aprendidos WHERE id = ?", (int(rateio_aprendido_id),))
            conn.commit()

    def _inserir_filhos_no_banco(
        self,
        cur: sqlite3.Cursor,
        pai_row: sqlite3.Row,
        pai_id: int,
        itens: List[Dict[str, Any]],
        origem_rateio: str,
    ) -> List[int]:
        linhas_calc = self.calcular_linhas_rateio(
            debito_total=float(pai_row["debito"] or 0.0),
            credito_total=float(pai_row["credito"] or 0.0),
            itens_rateio=itens,
        )

        ids_filhos: List[int] = []
        for linha in linhas_calc:
            cat_filho = linha["categoria"] if linha["categoria"] else (pai_row["categoria"] or None)
            sub_filho = linha["subcategoria"] if linha["subcategoria"] else (pai_row["subcategoria"] or None)

            cur.execute(
                """
                INSERT INTO lancamentos (
                    empresa_id, data, ano, mes, ano_mes,
                    favorecido, historico, centro_custo,
                    categoria, subcategoria, debito, credito,
                    arquivo_origem, parent_id, status_rateio, origem_rateio
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'RATEADO_FILHO', ?)
                """,
                (
                    int(pai_row["empresa_id"]),
                    pai_row["data"],
                    int(pai_row["ano"]),
                    int(pai_row["mes"]),
                    pai_row["ano_mes"],
                    pai_row["favorecido"],
                    pai_row["historico"],
                    linha["centro_custo"],
                    cat_filho,
                    sub_filho,
                    float(linha["debito"]),
                    float(linha["credito"]),
                    pai_row["arquivo_origem"],
                    int(pai_id),
                    origem_rateio,
                ),
            )
            ids_filhos.append(int(cur.lastrowid))

        return ids_filhos

    def aplicar_rateio_fixo(self, lancamento_id: int, rateio_fixo_id: int) -> List[int]:
        """Aplica um rateio fixo salvo sobre um lançamento existente, marcando o original como RATEADO_PAI."""
        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            cur.execute("SELECT * FROM lancamentos WHERE id = ?", (int(lancamento_id),))
            pai = cur.fetchone()
            if pai is None:
                raise ValueError(f"Lançamento ID {lancamento_id} não encontrado.")
            if (pai["status_rateio"] or "NORMAL") == "RATEADO_PAI":
                raise ValueError(f"Lançamento ID {lancamento_id} já foi rateado.")

            cur.execute("SELECT id, nome FROM rateios_fixos WHERE id = ? AND ativo = 1", (int(rateio_fixo_id),))
            fixo = cur.fetchone()
            if fixo is None:
                raise ValueError(f"Rateio fixo ID {rateio_fixo_id} não encontrado ou inativo.")

            cur.execute(
                """
                SELECT centro_custo, categoria, subcategoria, percentual
                  FROM rateios_fixos_itens
                 WHERE rateio_fixo_id = ?
                 ORDER BY id ASC
                """,
                (int(rateio_fixo_id),),
            )
            itens = [dict(r) for r in cur.fetchall()]
            if not itens:
                raise ValueError(f"Rateio fixo '{fixo['nome']}' não possui itens cadastrados.")

            origem = f"FIXO: {fixo['nome']}"
            cur.execute(
                """
                UPDATE lancamentos
                   SET status_rateio = 'RATEADO_PAI',
                       origem_rateio = ?
                 WHERE id = ?
                """,
                (origem, int(lancamento_id)),
            )
            ids_filhos = self._inserir_filhos_no_banco(cur, pai, int(lancamento_id), itens, origem)
            conn.commit()
            return ids_filhos

    def aplicar_rateio_manual(
        self,
        lancamento_id: int,
        itens: List[Dict[str, Any]],
        memorizar: bool = True,
    ) -> List[int]:
        """Aplica rateio manual em um lançamento existente e opcionalmente salva na memória por Favorecido + Histórico."""
        self.calcular_linhas_rateio(debito_total=100.0, credito_total=0.0, itens_rateio=itens)

        with self._conn_factory() as conn:
            self.inicializar_tabelas(conn)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            cur.execute("SELECT * FROM lancamentos WHERE id = ?", (int(lancamento_id),))
            pai = cur.fetchone()
            if pai is None:
                raise ValueError(f"Lançamento ID {lancamento_id} não encontrado.")
            if (pai["status_rateio"] or "NORMAL") == "RATEADO_PAI":
                raise ValueError(f"Lançamento ID {lancamento_id} já foi rateado.")

            origem = "MANUAL"
            cur.execute(
                """
                UPDATE lancamentos
                   SET status_rateio = 'RATEADO_PAI',
                       origem_rateio = ?
                 WHERE id = ?
                """,
                (origem, int(lancamento_id)),
            )
            ids_filhos = self._inserir_filhos_no_banco(cur, pai, int(lancamento_id), itens, origem)
            fav_pai = pai["favorecido"]
            hist_pai = pai["historico"]
            emp_id_pai = pai["empresa_id"]
            conn.commit()

        if memorizar:
            self.salvar_rateio_aprendido(
                favorecido=fav_pai,
                historico=hist_pai,
                itens=itens,
                empresa_id=int(emp_id_pai) if emp_id_pai is not None else None,
            )

        return ids_filhos

    @staticmethod
    def _obter_ccs_validos_na_conexao(conn: sqlite3.Connection, emp_nome: str) -> set[str]:
        tabelas = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='centros_custo'"
            ).fetchall()
        }
        if "centros_custo" not in tabelas:
            return set()

        cols = {info[1].lower() for info in conn.execute("PRAGMA table_info(centros_custo)").fetchall()}
        filtro_ativo = " AND COALESCE(ativo, 1) = 1" if "ativo" in cols else ""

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
            ek = (emp_r or "").strip().upper()
            por_emp.setdefault(ek, set())
            for c in (sigla_r, cod_r):
                if c:
                    por_emp[ek].add(c)
                    todas.add(c)

        return por_emp.get((emp_nome or "").strip().upper()) or todas

    def aplicar_rateios_aprendidos_na_empresa(self, conn: sqlite3.Connection, empresa_id: int) -> int:
        """
        Aplica rateios aprendidos automaticamente apenas aos lançamentos que estão
        pendentes de ajuste de Centro de Custo (vazio ou fora da base válida), deixando os corretos como estão.
        """
        self.inicializar_tabelas(conn)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        emp_row = cur.execute("SELECT nome FROM empresas WHERE id = ?", (int(empresa_id),)).fetchone()
        emp_nome = emp_row["nome"] if emp_row else ""
        ccs_validos = self._obter_ccs_validos_na_conexao(conn, emp_nome)

        cur.execute(
            """
            SELECT * FROM lancamentos
             WHERE empresa_id = ?
               AND COALESCE(status_rateio, 'NORMAL') = 'NORMAL'
             ORDER BY id ASC
            """,
            (int(empresa_id),),
        )
        candidatos = cur.fetchall()
        aplicados = 0

        for pai in candidatos:
            cc_atual = str(pai["centro_custo"] or "").strip().upper()
            cc_vazio_ou_invalido = (
                cc_atual in ("", "NAN", "NONE", "NULL")
                or (bool(ccs_validos) and cc_atual not in ccs_validos)
            )
            if not cc_vazio_ou_invalido:
                continue

            regra = self.buscar_rateio_aprendido(
                favorecido=pai["favorecido"],
                historico=pai["historico"],
                empresa_id=int(empresa_id),
            )
            if regra and regra.get("itens"):
                origem = f"AUTO_APRENDIDO ({regra['tipo_match']})"
                cur.execute(
                    """
                    UPDATE lancamentos
                       SET status_rateio = 'RATEADO_PAI',
                           origem_rateio = ?
                     WHERE id = ?
                    """,
                    (origem, int(pai["id"])),
                )
                self._inserir_filhos_no_banco(
                    cur=cur,
                    pai_row=pai,
                    pai_id=int(pai["id"]),
                    itens=regra["itens"],
                    origem_rateio=origem,
                )
                aplicados += 1

        return aplicados