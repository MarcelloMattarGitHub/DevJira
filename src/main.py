"""Jira.app — lista as pessoas com acesso ao Jira em um combobox."""
import math
import sys

from datetime import date, timedelta

from PySide6.QtCore import QDate, QObject, QPointF, QRectF, QThread, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QDateEdit,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSizePolicy, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

PROJ_DIAS = 60  # projeto ativo = tem horas lançadas nesse prazo e cards abertos
PERIODOS = ["Dia", "Semana", "Mês", "Ano"]


def intervalo(tipo: str, ref: date) -> tuple[date, date]:
    """[início, fim) do período que contém `ref` (semana: segunda a domingo)."""
    if tipo == "Dia":
        return ref, ref + timedelta(days=1)
    if tipo == "Semana":
        ini = ref - timedelta(days=ref.weekday())
        return ini, ini + timedelta(days=7)
    if tipo == "Mês":
        return ref.replace(day=1), date(ref.year + (ref.month == 12), ref.month % 12 + 1, 1)
    return date(ref.year, 1, 1), date(ref.year + 1, 1, 1)


def fmt_horas(seconds: int) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return f"{h}h{m:02d}"

MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
# Uma cor fixa por mês do calendário (Jan..Dez), para o mesmo mês ter sempre a mesma cor.
CORES_MES = ["#3B82F6", "#F97316", "#10B981", "#EF4444", "#8B5CF6", "#EAB308",
             "#06B6D4", "#EC4899", "#84CC16", "#F43F5E", "#6366F1", "#14B8A6"]


def ultimos_meses(ref: date, n: int = 12) -> list[tuple[int, int]]:
    """(ano, mês) dos n meses que terminam no mês de `ref`, do mais antigo ao atual."""
    idx = ref.year * 12 + ref.month - 1
    return [divmod(i, 12) for i in range(idx - n + 1, idx + 1)]


def fmt_horas_dec(seconds: float) -> str:
    texto = f"{seconds / 3600:.1f}".replace(".", ",")
    return (texto[:-2] if texto.endswith(",0") else texto) + "h"


class BarChart(QWidget):
    """Barras mensais, cada mês com sua cor; o mês atual fica em destaque."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.meses: list[tuple[int, int]] = []
        self.valores: list[int] = []  # segundos, mesma ordem de `meses`
        self.media = 0.0

    def set_data(self, meses, valores, media):
        self.meses, self.valores, self.media = meses, valores, media
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.meses:
            return
        w, h = self.width(), self.height()
        left, right, top, bottom = 44, 12, 22, 44
        area = QRectF(left, top, w - left - right, h - top - bottom)
        maxh = max(max(self.valores, default=0), self.media, 3600) / 3600
        passo = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000) if maxh / s <= 6)
        topo = (int(maxh // passo) + 1) * passo
        fonte = QFont(self.font())
        fonte.setPointSize(10)
        p.setFont(fonte)
        grade, texto = QColor(128, 128, 128, 60), self.palette().text().color()

        for v in range(0, int(topo) + 1, passo):  # grade horizontal e eixo Y
            y = area.bottom() - area.height() * v / topo
            p.setPen(QPen(grade, 1))
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            p.setPen(texto)
            p.drawText(QRectF(0, y - 9, left - 6, 18), Qt.AlignRight | Qt.AlignVCenter, f"{v}h")

        n = len(self.meses)
        slot = area.width() / n
        larg = slot * 0.62
        for i, ((ano, mes), seg) in enumerate(zip(self.meses, self.valores)):
            atual = i == n - 1
            cor = QColor(CORES_MES[mes])
            x = area.left() + slot * i + (slot - larg) / 2
            altura = area.height() * (seg / 3600) / topo
            barra = QRectF(x, area.bottom() - altura, larg, altura)
            p.setPen(QPen(texto, 2) if atual else Qt.NoPen)
            p.setBrush(cor)
            p.drawRoundedRect(barra, 3, 3)
            p.setPen(texto)
            f = QFont(fonte)
            f.setBold(atual)
            p.setFont(f)
            p.drawText(QRectF(x - slot, barra.top() - 18, larg + 2 * slot, 16),
                       Qt.AlignHCenter | Qt.AlignBottom, fmt_horas_dec(seg).replace("h", ""))
            p.drawText(QRectF(area.left() + slot * i, area.bottom() + 4, slot, 38),
                       Qt.AlignHCenter | Qt.AlignTop,
                       f"{MESES[mes]}\n{str(ano)[2:]}")
            p.setFont(fonte)

        if self.media > 0:  # média dos meses anteriores ao atual
            y = area.bottom() - area.height() * (self.media / 3600) / topo
            p.setPen(QPen(texto, 1.4, Qt.DashLine))
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))


CORES_PIZZA = ["#3B82F6", "#F97316", "#10B981", "#EF4444", "#8B5CF6", "#EAB308",
               "#06B6D4", "#EC4899", "#84CC16", "#6366F1", "#14B8A6", "#A16207"]


def cor_pizza(i: int) -> QColor:
    """Cor da i-ésima fatia: paleta fixa e, se passar dela, matizes extras."""
    return QColor(CORES_PIZZA[i]) if i < len(CORES_PIZZA) else QColor.fromHsv((i * 47) % 360, 170, 210)


class PieChart(QWidget):
    """Pizza de horas por recurso, com legenda (nome, horas e %) na mesma ordem da tabela."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.fatias: list[tuple[str, int]] = []  # (nome, segundos), só quem tem horas

    def set_data(self, fatias):
        self.fatias = fatias
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        texto = self.palette().text().color()
        total = sum(seg for _, seg in self.fatias)
        if not total:
            p.setPen(texto)
            p.drawText(self.rect(), Qt.AlignCenter, "Sem horas lançadas no período.")
            return
        w, h = self.width(), self.height()
        d = max(60, min(h - 16, int(w * 0.5)))
        pie = QRectF(8, (h - d) / 2, d, d)
        ang = 90 * 16  # começa no topo, sentido horário
        fonte = QFont(self.font())
        fonte.setPointSize(10)
        p.setFont(fonte)
        for i, (_, seg) in enumerate(self.fatias):
            span = round(-360 * 16 * seg / total)
            p.setPen(QPen(self.palette().window().color(), 1.5))
            p.setBrush(cor_pizza(i))
            p.drawPie(pie, ang, span)
            if seg / total >= 0.06:  # percentual dentro da fatia, se couber
                meio = math.radians((ang + span / 2) / 16)
                c = pie.center()
                r = d / 2 * 0.64
                pos = QPointF(c.x() + r * math.cos(meio), c.y() - r * math.sin(meio))
                p.setPen(QColor("white"))
                f = QFont(fonte)
                f.setBold(True)
                p.setFont(f)
                p.drawText(QRectF(pos.x() - 28, pos.y() - 10, 56, 20), Qt.AlignCenter,
                           f"{seg / total * 100:.0f}%")
                p.setFont(fonte)
            ang += span

        x = pie.right() + 18  # legenda
        largura = w - x - 6
        if largura < 60:
            return
        fm = QFontMetrics(fonte)
        linha = 22
        topo = max(4, (h - linha * (len(self.fatias) + 1)) / 2)
        p.setPen(texto)
        f = QFont(fonte)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(x, topo, largura, linha), Qt.AlignVCenter, f"Total: {fmt_horas(total)}")
        p.setFont(fonte)
        for i, (nome, seg) in enumerate(self.fatias):
            y = topo + linha * (i + 1)
            if y + linha > h:
                break
            p.setPen(Qt.NoPen)
            p.setBrush(cor_pizza(i))
            p.drawRoundedRect(QRectF(x, y + 5, 12, 12), 2, 2)
            detalhe = f"  {fmt_horas(seg)} ({seg / total * 100:.0f}%)"
            nome = fm.elidedText(nome, Qt.ElideRight, max(20, largura - 18 - fm.horizontalAdvance(detalhe)))
            p.setPen(texto)
            p.drawText(QRectF(x + 18, y, largura - 18, linha), Qt.AlignVCenter, nome + detalhe)


import config
from jira_client import JiraClient, JiraError


class UsersWorker(QObject):
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    def run(self):
        try:
            client = JiraClient(self.cfg["url"], self.cfg["email"], self.cfg["token"])
            self.done.emit(client.get_users())
        except JiraError as e:
            self.failed.emit(str(e))
        except Exception as e:  # não deixar a thread morrer em silêncio
            self.failed.emit(f"Erro inesperado: {e}")


class HoursWorker(QObject):
    done = Signal(int, list)  # (id da requisição, resultado)
    failed = Signal(int, str)

    def __init__(self, cfg: dict, req_id: int, account_id: str, start: str, end: str):
        super().__init__()
        self.cfg, self.req_id = cfg, req_id
        self.account_id, self.start, self.end = account_id, start, end

    def run(self):
        try:
            client = JiraClient(self.cfg["url"], self.cfg["email"], self.cfg["token"])
            self.done.emit(self.req_id, client.get_worked_hours(self.account_id, self.start, self.end))
        except JiraError as e:
            self.failed.emit(self.req_id, str(e))
        except Exception as e:
            self.failed.emit(self.req_id, f"Erro inesperado: {e}")


class MonthlyWorker(QObject):
    done = Signal(int, str, dict)  # (id da requisição, account_id, {'YYYY-MM': segundos})
    failed = Signal(int, str)

    def __init__(self, cfg: dict, req_id: int, account_id: str, start: str, end: str):
        super().__init__()
        self.cfg, self.req_id = cfg, req_id
        self.account_id, self.start, self.end = account_id, start, end

    def run(self):
        try:
            client = JiraClient(self.cfg["url"], self.cfg["email"], self.cfg["token"])
            self.done.emit(self.req_id, self.account_id,
                           client.get_monthly_hours(self.account_id, self.start, self.end))
        except JiraError as e:
            self.failed.emit(self.req_id, str(e))
        except Exception as e:
            self.failed.emit(self.req_id, f"Erro inesperado: {e}")


class ProjectsWorker(QObject):
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    def run(self):
        try:
            client = JiraClient(self.cfg["url"], self.cfg["email"], self.cfg["token"])
            self.done.emit(client.get_active_projects(PROJ_DIAS))
        except JiraError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"Erro inesperado: {e}")


class ResourcesWorker(QObject):
    done = Signal(int, str, list)  # (id da requisição, chave do projeto, recursos)
    failed = Signal(int, str)

    def __init__(self, cfg: dict, req_id: int, key: str):
        super().__init__()
        self.cfg, self.req_id, self.key = cfg, req_id, key

    def run(self):
        try:
            client = JiraClient(self.cfg["url"], self.cfg["email"], self.cfg["token"])
            self.done.emit(self.req_id, self.key, client.get_project_resources(self.key, PROJ_DIAS))
        except JiraError as e:
            self.failed.emit(self.req_id, str(e))
        except Exception as e:
            self.failed.emit(self.req_id, f"Erro inesperado: {e}")


class ReportWorker(QObject):
    done = Signal(int, list)
    failed = Signal(int, str)

    def __init__(self, cfg: dict, req_id: int, start: str, end: str):
        super().__init__()
        self.cfg, self.req_id, self.start, self.end = cfg, req_id, start, end

    def run(self):
        try:
            client = JiraClient(self.cfg["url"], self.cfg["email"], self.cfg["token"])
            self.done.emit(self.req_id, client.get_hours_report(self.start, self.end))
        except JiraError as e:
            self.failed.emit(self.req_id, str(e))
        except Exception as e:
            self.failed.emit(self.req_id, f"Erro inesperado: {e}")


class ConfigDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Conexão com o Jira")
        self.setMinimumWidth(420)
        self.url = QLineEdit(cfg.get("url", ""))
        self.url.setPlaceholderText("https://suaempresa.atlassian.net")
        self.email = QLineEdit(cfg.get("email", ""))
        self.token = QLineEdit(cfg.get("token", ""))
        self.token.setEchoMode(QLineEdit.Password)
        form = QFormLayout()
        form.addRow("URL do Jira", self.url)
        form.addRow("E-mail", self.email)
        form.addRow("API token", self.token)
        hint = QLabel(
            '<a href="https://id.atlassian.com/manage-profile/security/api-tokens">'
            "Criar API token</a>"
        )
        hint.setOpenExternalLinks(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(buttons)

    def values(self) -> dict:
        return {"url": self.url.text().strip(), "email": self.email.text().strip(),
                "token": self.token.text().strip()}


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Jira")
        self.setMinimumSize(520, 520)
        self.cfg = config.load()
        self.thread = None
        self.hours_threads = []  # mantém as threads vivas até terminarem
        self.hours_req = 0
        self.total_prefixo = "Total: "
        self.dash_threads = []
        self.dash_req = 0
        self.dash_cache = {}  # account_id -> {'YYYY-MM': segundos}
        self.proj_threads = []
        self.res_threads = []
        self.rep_threads = []
        self.rep_req = 0
        self.proj_loaded = False
        self.res_req = 0
        self.res_cache = {}  # chave do projeto -> recursos

        self.combo = QComboBox()
        self.combo.setEditable(True)  # permite digitar para filtrar
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        self.status = QLabel("")
        self.periodo = QComboBox()
        self.periodo.addItems(PERIODOS)
        self.periodo.setCurrentText("Mês")
        self.data = QDateEdit(QDate.currentDate())
        self.data.setCalendarPopup(True)
        self.data.setDisplayFormat("dd/MM/yyyy")
        self.total = QLabel("")
        self.total.setStyleSheet("font-size: 20px; font-weight: bold;")
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Issue", "Resumo", "Datas trabalhadas", "Horas"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.combo.currentIndexChanged.connect(self.load_hours)
        self.periodo.currentIndexChanged.connect(self.load_hours)
        self.data.dateChanged.connect(self.load_hours)
        self.reload_btn = QPushButton("Atualizar")
        self.reload_btn.clicked.connect(self.load_users)
        cfg_btn = QPushButton("Configurar conexão…")
        cfg_btn.clicked.connect(self.edit_config)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Pessoas com acesso ao Jira:"))
        lay.addWidget(self.combo)
        lay.addWidget(self.status)
        horas_tab = QWidget()
        hl = QVBoxLayout(horas_tab)
        periodo = QHBoxLayout()
        periodo.addWidget(QLabel("Período:"))
        periodo.addWidget(self.periodo)
        periodo.addWidget(QLabel("em"))
        periodo.addWidget(self.data)
        self.intervalo_lbl = QLabel("")
        periodo.addWidget(self.intervalo_lbl)
        periodo.addStretch()
        hl.addLayout(periodo)
        hl.addWidget(self.total)
        hl.addWidget(self.table)

        dash_tab = QWidget()
        dl = QVBoxLayout(dash_tab)
        self.dash_titulo = QLabel("Selecione uma pessoa.")
        self.dash_titulo.setStyleSheet("font-size: 16px; font-weight: bold;")
        self.kpi_atual, self.kpi_media, self.kpi_var = QLabel(), QLabel(), QLabel()
        kpis = QHBoxLayout()
        for lbl in (self.kpi_atual, self.kpi_media, self.kpi_var):
            lbl.setStyleSheet("font-size: 14px; padding: 8px 12px; border: 1px solid rgba(128,128,128,0.5); "
                              "border-radius: 8px;")
            kpis.addWidget(lbl)
        self.chart = BarChart()
        self.dash_legenda = QLabel("")
        self.dash_legenda.setStyleSheet("color: gray;")
        dl.addWidget(self.dash_titulo)
        dl.addLayout(kpis)
        dl.addWidget(self.chart, 1)
        dl.addWidget(self.dash_legenda)

        proj_tab = QWidget()
        pl = QVBoxLayout(proj_tab)
        self.proj_status = QLabel("")
        self.proj_table = QTableWidget(0, 4)
        self.proj_table.setHorizontalHeaderLabels(["Chave", "Projeto", "Tipo", "Responsável"])
        self.proj_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.proj_table.verticalHeader().setVisible(False)
        self.proj_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.proj_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.proj_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.proj_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.proj_table.setSelectionMode(QTableWidget.SingleSelection)
        self.proj_table.itemSelectionChanged.connect(self.load_resources)
        self.res_titulo = QLabel(
            f"Clique em um projeto para ver os recursos alocados "
            f"(horas dos últimos {PROJ_DIAS} dias e cards abertos atribuídos).")
        self.res_titulo.setStyleSheet("font-weight: bold;")
        self.res_table = QTableWidget(0, 3)
        self.res_table.setHorizontalHeaderLabels(
            ["Recurso", f"Horas ({PROJ_DIAS}d)", "Cards abertos"])
        self.res_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.res_table.verticalHeader().setVisible(False)
        self.res_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2):
            self.res_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        pl.addWidget(self.proj_status)
        pl.addWidget(self.proj_table, 3)
        pl.addWidget(self.res_titulo)
        self.pizza = PieChart()
        res_lay = QHBoxLayout()
        res_lay.addWidget(self.res_table, 1)
        res_lay.addWidget(self.pizza, 1)
        pl.addLayout(res_lay, 2)

        rep_tab = QWidget()
        rl = QVBoxLayout(rep_tab)
        self.rep_periodo = QComboBox()
        self.rep_periodo.addItems(PERIODOS)
        self.rep_periodo.setCurrentText("Mês")
        self.rep_data = QDateEdit(QDate.currentDate())
        self.rep_data.setCalendarPopup(True)
        self.rep_data.setDisplayFormat("dd/MM/yyyy")
        self.rep_btn = QPushButton("Gerar relatório")
        self.rep_btn.clicked.connect(self.load_report)
        self.rep_intervalo = QLabel("")
        rcab = QHBoxLayout()
        for w in (QLabel("Período:"), self.rep_periodo, QLabel("até"), self.rep_data,
                  self.rep_btn, self.rep_intervalo):
            rcab.addWidget(w)
        rcab.addStretch()
        self.rep_total = QLabel("Escolha o período e a data e clique em Gerar relatório.")
        self.rep_total.setStyleSheet("font-size: 16px; font-weight: bold;")
        self.rep_table = QTableWidget(0, 5)
        self.rep_table.setHorizontalHeaderLabels(["Pessoa", "Horas", "% do total", "Dias trabalhados", "Cards"])
        self.rep_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.rep_table.verticalHeader().setVisible(False)
        self.rep_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3, 4):
            self.rep_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        rl.addLayout(rcab)
        rl.addWidget(self.rep_total)
        rl.addWidget(self.rep_table)

        self.tabs = QTabWidget()
        self.tabs.addTab(horas_tab, "Horas")
        self.tabs.addTab(dash_tab, "Dashboard")
        self.tabs.addTab(proj_tab, "Projetos")
        self.tabs.addTab(rep_tab, "Relatório")
        self.tabs.currentChanged.connect(self.load_dashboard)
        self.tabs.currentChanged.connect(self.load_projects)
        self.combo.currentIndexChanged.connect(self.load_dashboard)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.reload_btn)
        lay.addWidget(cfg_btn)

        if all(self.cfg.get(k) for k in ("url", "email", "token")):
            self.load_users()
        else:
            self.edit_config()

    def edit_config(self):
        dlg = ConfigDialog(self.cfg, self)
        if dlg.exec() == QDialog.Accepted:
            self.cfg = dlg.values()
            config.save(**self.cfg)
            self.load_users()

    def load_users(self):
        if self.thread and self.thread.isRunning():
            return
        self.combo.clear()
        self.dash_cache.clear()
        self.proj_loaded = False
        self.res_cache.clear()
        self.load_projects()
        self.reload_btn.setEnabled(False)
        self.status.setText("Carregando usuários…")
        self.thread = QThread(self)
        self.worker = UsersWorker(self.cfg)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.done.connect(self.on_users)
        self.worker.failed.connect(self.on_error)
        for sig in (self.worker.done, self.worker.failed):
            sig.connect(self.thread.quit)
        self.thread.start()

    def on_users(self, users: list):
        for u in users:
            self.combo.addItem(u.get("displayName", "?"), u.get("accountId"))
        self.status.setText(f"{len(users)} pessoas")
        self.reload_btn.setEnabled(True)

    def load_hours(self, *_):
        self.hours_req += 1  # invalida respostas de seleções anteriores
        self.table.setRowCount(0)
        account_id = self.combo.currentData()
        if not account_id:
            self.total.setText("")
            return
        tipo = self.periodo.currentText()
        ini, fim = intervalo(tipo, self.data.date().toPython())
        start, end = ini.isoformat(), fim.isoformat()
        self.intervalo_lbl.setText(f"({ini:%d/%m/%Y} a {fim - timedelta(days=1):%d/%m/%Y})")
        self.total_prefixo = f"Total ({tipo.lower()}): "
        self.total.setText("Calculando horas…")
        thread, worker = QThread(self), HoursWorker(self.cfg, self.hours_req, account_id, start, end)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self.on_hours)
        worker.failed.connect(self.on_hours_error)
        for sig in (worker.done, worker.failed):
            sig.connect(thread.quit)
        thread.finished.connect(self._limpar_threads)
        self.hours_threads.append((thread, worker))
        thread.start()

    def on_hours(self, req_id: int, rows: list):
        if req_id != self.hours_req:
            return
        total = sum(r["seconds"] for r in rows)
        self.total.setText(f"{self.total_prefixo}{fmt_horas(total)}")
        self.table.setRowCount(len(rows) + 1)  # +1: linha de total consolidado
        for i, r in enumerate(rows):
            datas = ", ".join(f"{d[8:10]}/{d[5:7]}" for d in r["dates"])
            self.table.setItem(i, 0, QTableWidgetItem(r["key"]))
            self.table.setItem(i, 1, QTableWidgetItem(r["summary"]))
            self.table.setItem(i, 2, QTableWidgetItem(datas))
            self._set_horas(i, fmt_horas(r["seconds"]))
        fim = len(rows)
        todas = {d for r in rows for d in r["dates"]}
        for col, texto in enumerate(["TOTAL", "", f"{len(todas)} dia(s) trabalhado(s)"]):
            item = QTableWidgetItem(texto)
            item.setFont(self._negrito())
            self.table.setItem(fim, col, item)
        self._set_horas(fim, fmt_horas(total), negrito=True)

    def _negrito(self):
        f = self.table.font()
        f.setBold(True)
        return f

    def _set_horas(self, row: int, texto: str, negrito: bool = False):
        item = QTableWidgetItem(texto)
        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if negrito:
            item.setFont(self._negrito())
        self.table.setItem(row, 3, item)

    def _limpar_threads(self):
        """Roda na thread principal: solta só as threads que já terminaram."""
        self.hours_threads[:] = [t for t in self.hours_threads if t[0].isRunning()]
        self.dash_threads[:] = [t for t in self.dash_threads if t[0].isRunning()]
        self.proj_threads[:] = [t for t in self.proj_threads if t[0].isRunning()]
        self.res_threads[:] = [t for t in self.res_threads if t[0].isRunning()]
        self.rep_threads[:] = [t for t in self.rep_threads if t[0].isRunning()]

    def load_report(self):
        self.rep_req += 1
        tipo = self.rep_periodo.currentText()
        ate = self.rep_data.date().toPython()
        ini, _ = intervalo(tipo, ate)
        self.rep_intervalo.setText(f"({ini:%d/%m/%Y} a {ate:%d/%m/%Y})")
        self.rep_table.setRowCount(0)
        self.rep_total.setText("Calculando horas de todos…")
        self.rep_btn.setEnabled(False)
        thread = QThread(self)
        worker = ReportWorker(self.cfg, self.rep_req, ini.isoformat(), (ate + timedelta(days=1)).isoformat())
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self.on_report)
        worker.failed.connect(self.on_report_error)
        for sig in (worker.done, worker.failed):
            sig.connect(thread.quit)
        thread.finished.connect(self._limpar_threads)
        self.rep_threads.append((thread, worker))
        thread.start()

    def on_report(self, req_id: int, rows: list):
        if req_id != self.rep_req:
            return
        self.rep_btn.setEnabled(True)
        com_horas = {r["account_id"] for r in rows}
        for i in range(self.combo.count()):  # inclui quem não lançou nada
            if self.combo.itemData(i) not in com_horas:
                rows.append({"account_id": self.combo.itemData(i), "name": self.combo.itemText(i),
                             "seconds": 0, "days": 0, "issues": 0})
        total = sum(r["seconds"] for r in rows)
        trabalharam = sum(1 for r in rows if r["seconds"])
        self.rep_total.setText(f"Total: {fmt_horas(total)} — {trabalharam} pessoa(s) com horas lançadas")
        self.rep_table.setRowCount(len(rows) + 1)

        def put(row, col, texto, negrito=False):
            item = QTableWidgetItem(texto)
            if col:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if negrito:
                f = item.font()
                f.setBold(True)
                item.setFont(f)
            self.rep_table.setItem(row, col, item)

        for i, r in enumerate(rows):
            sec = r["seconds"]
            put(i, 0, r["name"])
            put(i, 1, fmt_horas(sec) if sec else "—")
            put(i, 2, f"{sec / total * 100:.1f}%".replace(".", ",") if sec else "—")
            put(i, 3, str(r["days"]) if sec else "—")
            put(i, 4, str(r["issues"]) if sec else "—")
        fim = len(rows)
        for col, texto in enumerate(["TOTAL", fmt_horas(total), "100%" if total else "—", "", ""]):
            put(fim, col, texto, negrito=True)

    def on_report_error(self, req_id: int, msg: str):
        if req_id != self.rep_req:
            return
        self.rep_btn.setEnabled(True)
        self.rep_total.setText("Falha ao gerar o relatório.")
        QMessageBox.warning(self, "Erro", msg)

    def load_resources(self):
        self.res_req += 1  # invalida respostas de projetos clicados antes
        linhas = self.proj_table.selectionModel().selectedRows()
        if not linhas:
            return
        key = self.proj_table.item(linhas[0].row(), 0).text()
        nome = self.proj_table.item(linhas[0].row(), 1).text()
        self.res_titulo.setText(f"Recursos alocados — {nome} ({key})")
        if key in self.res_cache:
            self.render_resources(self.res_cache[key])
            return
        self.res_table.setRowCount(0)
        self.pizza.set_data([])
        self.res_titulo.setText(f"Recursos alocados — {nome} ({key}): calculando…")
        thread, worker = QThread(self), ResourcesWorker(self.cfg, self.res_req, key)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self.on_resources)
        worker.failed.connect(self.on_resources_error)
        for sig in (worker.done, worker.failed):
            sig.connect(thread.quit)
        thread.finished.connect(self._limpar_threads)
        self.res_threads.append((thread, worker))
        thread.start()

    def on_resources(self, req_id: int, key: str, rows: list):
        self.res_cache[key] = rows
        if req_id != self.res_req:
            return
        linhas = self.proj_table.selectionModel().selectedRows()
        nome = self.proj_table.item(linhas[0].row(), 1).text() if linhas else key
        self.res_titulo.setText(f"Recursos alocados — {nome} ({key})")
        self.render_resources(rows)

    def render_resources(self, rows: list):
        self.res_table.setRowCount(len(rows))
        self.pizza.set_data([(r["name"], r["seconds"]) for r in rows if r["seconds"]])
        cor = 0  # mesma ordem e mesma cor da pizza (só quem tem horas)
        for i, r in enumerate(rows):
            item = QTableWidgetItem(r["name"])
            if r["seconds"]:
                pm = QPixmap(12, 12)
                pm.fill(cor_pizza(cor))
                item.setIcon(QIcon(pm))
                cor += 1
            self.res_table.setItem(i, 0, item)
            for col, texto in ((1, fmt_horas(r["seconds"]) if r["seconds"] else "—"),
                               (2, str(r["open"]) if r["open"] else "—")):
                item = QTableWidgetItem(texto)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.res_table.setItem(i, col, item)

    def on_resources_error(self, req_id: int, msg: str):
        if req_id != self.res_req:
            return
        self.res_titulo.setText("Falha ao buscar os recursos.")
        QMessageBox.warning(self, "Erro", msg)

    def load_projects(self, *_):
        if self.tabs.currentIndex() != 2 or self.proj_loaded or self.proj_threads:
            return  # só consulta quando a aba está visível, uma vez por carga
        if not all(self.cfg.get(k) for k in ("url", "email", "token")):
            return
        self.proj_status.setText("Carregando projetos…")
        thread, worker = QThread(self), ProjectsWorker(self.cfg)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self.on_projects)
        worker.failed.connect(self.on_projects_error)
        for sig in (worker.done, worker.failed):
            sig.connect(thread.quit)
        thread.finished.connect(self._limpar_threads)
        self.proj_threads.append((thread, worker))
        thread.start()

    def on_projects(self, projects: list):
        self.proj_loaded = True
        self.proj_table.setRowCount(len(projects))
        tipos = {"software": "Software", "business": "Negócios", "service_desk": "Service desk"}
        for i, p in enumerate(projects):
            tipo = tipos.get(p.get("projectTypeKey"), p.get("projectTypeKey") or "")
            lead = (p.get("lead") or {}).get("displayName", "")
            for col, texto in enumerate([p.get("key", ""), p.get("name", ""), tipo, lead]):
                self.proj_table.setItem(i, col, QTableWidgetItem(texto))
        self.proj_status.setText(
            f"{len(projects)} projeto(s) com cards abertos e horas lançadas nos últimos {PROJ_DIAS} dias")

    def on_projects_error(self, msg: str):
        self.proj_status.setText("Falha ao carregar projetos.")
        QMessageBox.warning(self, "Erro", msg)

    def load_dashboard(self, *_):
        self.dash_req += 1
        if self.tabs.currentIndex() != 1:
            return  # só consulta o Jira quando a aba está visível
        account_id = self.combo.currentData()
        if not account_id:
            return
        nome = self.combo.currentText()
        self.dash_titulo.setText(f"{nome} — horas por mês (últimos 12 meses)")
        if account_id in self.dash_cache:
            self.render_dashboard(self.dash_cache[account_id])
            return
        for lbl in (self.kpi_atual, self.kpi_media, self.kpi_var):
            lbl.setText("Calculando…")
        self.chart.set_data([], [], 0)
        meses = ultimos_meses(date.today())
        (a0, m0), (a1, m1) = meses[0], meses[-1]
        start = date(a0, m0 + 1, 1).isoformat()
        end = date(a1 + (m1 == 11), (m1 + 1) % 12 + 1, 1).isoformat()
        thread = QThread(self)
        worker = MonthlyWorker(self.cfg, self.dash_req, account_id, start, end)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self.on_dashboard)
        worker.failed.connect(self.on_dashboard_error)
        for sig in (worker.done, worker.failed):
            sig.connect(thread.quit)
        thread.finished.connect(self._limpar_threads)
        self.dash_threads.append((thread, worker))
        thread.start()

    def on_dashboard(self, req_id: int, account_id: str, data: dict):
        self.dash_cache[account_id] = data
        if req_id == self.dash_req:
            self.render_dashboard(data)

    def render_dashboard(self, data: dict):
        meses = ultimos_meses(date.today())
        valores = [data.get(f"{a}-{m + 1:02d}", 0) for a, m in meses]
        anteriores = valores[:-1]
        media = sum(anteriores) / len(anteriores)
        atual = valores[-1]
        a, m = meses[-1]
        self.kpi_atual.setText(f"<b>{MESES[m]}/{a} (atual)</b><br>{fmt_horas(atual)}")
        self.kpi_media.setText(f"<b>Média dos 11 meses anteriores</b><br>{fmt_horas(round(media))}")
        if media:
            var = (atual - media) / media * 100
            seta = "▲" if var >= 0 else "▼"
            self.kpi_var.setText(f"<b>Atual vs. média</b><br>{seta} {abs(var):.0f}%")
        else:
            self.kpi_var.setText("<b>Atual vs. média</b><br>—")
        self.chart.set_data(meses, valores, media)
        self.dash_legenda.setText(
            "Barra com contorno = mês atual (parcial). Linha tracejada = média dos meses anteriores. "
            "Valores em horas.")

    def on_dashboard_error(self, req_id: int, msg: str):
        if req_id != self.dash_req:
            return
        for lbl in (self.kpi_atual, self.kpi_media, self.kpi_var):
            lbl.setText("Falha ao buscar horas.")
        QMessageBox.warning(self, "Erro", msg)

    def on_hours_error(self, req_id: int, msg: str):
        if req_id != self.hours_req:
            return
        self.total.setText("Falha ao buscar horas.")
        QMessageBox.warning(self, "Erro", msg)

    def on_error(self, msg: str):
        self.status.setText("Falha ao carregar.")
        self.reload_btn.setEnabled(True)
        QMessageBox.warning(self, "Erro", msg)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = Window()
    win.show()
    sys.exit(app.exec())
