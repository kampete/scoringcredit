# =============================================================================
# CréditScore AI Cameroun - Page UI : Stock Agents & Redistribution
# =============================================================================
"""
Nouvel onglet ajouté à MainWindow : gestion du stock de crédit des agents
commerciaux (MVP saisie manuelle / import CSV) et redistribution entre
agents en surplus et agents en risque de rupture.
"""
from datetime import datetime
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

import database as db
import stock_database as sdb
import agents_commerciaux as ac
import csv_stock_import as csv_import
import demand_forecast as forecast
import redistribution_engine as redist
import financement_agents as fin
from config import (COLORS, OPERATORS, DATA_DIR, STOCK_ML_MIN_SAMPLES,
                    DEPARTEMENTS_CAMEROUN_PAR_REGION, REGIONS_CAMEROUN,
                    ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT)


def _fmt_fcfa(montant) -> str:
    try:
        return f"{montant:,.0f}".replace(",", " ") + " FCFA"
    except (TypeError, ValueError):
        return "—"


class ForecastTrainWorker(QThread):
    """Entraîne le modèle ML de prévision de la demande / approvisionnement
    des agents commerciaux en arrière-plan (ne bloque pas l'UI). Utilise
    l'historique réel de ventes (stock_mouvements) — voir demand_forecast.py."""
    result_ready = pyqtSignal(object)
    error = pyqtSignal(str)

    def run(self):
        try:
            metadata = forecast.train_forecast_model()
            self.result_ready.emit(metadata)
        except Exception as e:
            self.error.emit(str(e))


class CsvPredictionImportWorker(QThread):
    """Importe en arrière-plan le fichier CSV/Excel d'un agent destiné à la
    prédiction (ne bloque pas l'UI pendant la lecture/écriture en base) et
    renvoie, en plus du rapport d'import, un aperçu brut du contenu du
    fichier pour affichage."""
    result_ready = pyqtSignal(object, object)  # (rapport, lignes_apercu)
    error = pyqtSignal(str)

    def __init__(self, chemin, importateur_user_id=None):
        super().__init__()
        self.chemin = chemin
        self.importateur_user_id = importateur_user_id

    def run(self):
        try:
            lignes_apercu = csv_import.lire_apercu_fichier(self.chemin)
            rapport = csv_import.importer_csv_stock_auto(self.chemin, importateur_user_id=self.importateur_user_id)
            self.result_ready.emit(rapport, lignes_apercu)
        except Exception as e:
            self.error.emit(str(e))


class NouvelAgentDialog(QDialog):
    """Créer un compte agent (role='agent') directement depuis l'onglet Stock —
    évite de bloquer l'utilisateur qui n'a nulle part ailleurs dans l'appli
    pour créer ce type de compte."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nouveau compte agent")
        self.setMinimumWidth(360)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(10)
        self.txt_nom = QLineEdit()
        self.txt_nom.setPlaceholderText("Ex: Jean Mbarga")
        self.txt_username = QLineEdit()
        self.txt_username.setPlaceholderText("Ex: jean.agent")
        self.txt_email = QLineEdit()
        self.txt_email.setPlaceholderText("Optionnel")
        self.txt_password = QLineEdit()
        self.txt_password.setEchoMode(QLineEdit.Password)
        self.txt_password.setPlaceholderText("Min. 6 caractères")
        form.addRow("Nom complet:", self.txt_nom)
        form.addRow("Nom d'utilisateur:", self.txt_username)
        form.addRow("Email:", self.txt_email)
        form.addRow("Mot de passe:", self.txt_password)
        layout.addLayout(form)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setObjectName("btn_flat")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("✅  Créer l'agent")
        btn_ok.setObjectName("btn_success")
        btn_ok.clicked.connect(self._valider)
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_ok)
        layout.addLayout(btn_bar)

    def _valider(self):
        if not self.txt_nom.text().strip() or not self.txt_username.text().strip():
            QMessageBox.warning(self, "Erreur", "Nom complet et nom d'utilisateur obligatoires.")
            return
        if len(self.txt_password.text()) < 6:
            QMessageBox.warning(self, "Erreur", "Mot de passe : 6 caractères minimum.")
            return
        self.accept()

    def get_values(self) -> dict:
        return {
            "full_name": self.txt_nom.text().strip(),
            "username": self.txt_username.text().strip(),
            "email": self.txt_email.text().strip() or None,
            "password": self.txt_password.text(),
        }


class NouveauCycleDialog(QDialog):
    """Démarrer ou renouveler le cycle de stock d'un agent après un
    réapprovisionnement opérateur."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nouveau cycle de stock")
        self.setMinimumWidth(380)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(10)

        agent_row = QHBoxLayout()
        self.cmb_agent = QComboBox()
        self._recharger_agents()
        btn_nouvel_agent = QPushButton("➕ Nouvel agent")
        btn_nouvel_agent.setObjectName("btn_flat")
        btn_nouvel_agent.clicked.connect(self._creer_agent)
        agent_row.addWidget(self.cmb_agent, stretch=1)
        agent_row.addWidget(btn_nouvel_agent)

        self.cmb_operateur = QComboBox()
        self.cmb_operateur.addItems(OPERATORS[:2])  # MTN / Orange (Express Union hors périmètre stock)

        self.txt_numero_commercial = QLineEdit()
        self.txt_numero_commercial.setPlaceholderText("Ex: +237690123456 (numéro communiqué aux clients)")

        self.txt_ville = QLineEdit()
        self.txt_ville.setPlaceholderText("Ex: Maroua")
        self.txt_quartier = QLineEdit()
        self.txt_quartier.setPlaceholderText("Ex: Domayo")

        # Découpage administratif de rattachement de l'agent, en cascade
        # cohérente : Région (10) → Département (58, filtré selon la région
        # choisie) → Arrondissement (filtré selon le département choisi).
        # Permet à un fournisseur d'agents commerciaux, lui-même rattaché à
        # un département, de ne voir/contacter que les agents de son
        # département.
        self.cmb_region = QComboBox()
        self.cmb_region.addItem("— Non renseignée —", None)
        for region in REGIONS_CAMEROUN:
            self.cmb_region.addItem(region, region)

        self.cmb_departement = QComboBox()
        self.cmb_departement.addItem("— Non renseigné —", None)
        self.cmb_departement.setEnabled(False)

        self.cmb_arrondissement = QComboBox()
        self.cmb_arrondissement.addItem("— Non renseigné —", None)
        self.cmb_arrondissement.setEnabled(False)
        self.cmb_arrondissement.setEditable(True)

        def _on_region_changed():
            region = self.cmb_region.currentData()
            self.cmb_departement.blockSignals(True)
            self.cmb_departement.clear()
            if region:
                self.cmb_departement.addItem("— Choisir un département —", None)
                for dep in DEPARTEMENTS_CAMEROUN_PAR_REGION.get(region, []):
                    self.cmb_departement.addItem(dep, dep)
                self.cmb_departement.setEnabled(True)
            else:
                self.cmb_departement.addItem("— Non renseigné —", None)
                self.cmb_departement.setEnabled(False)
            self.cmb_departement.blockSignals(False)
            _on_departement_changed()

        def _on_departement_changed():
            departement = self.cmb_departement.currentData()
            self.cmb_arrondissement.clear()
            if departement:
                arrondissements = ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT.get(departement, [])
                self.cmb_arrondissement.addItem("— Choisir un arrondissement —", None)
                for arr in arrondissements:
                    self.cmb_arrondissement.addItem(arr, arr)
                self.cmb_arrondissement.setEnabled(True)
                self.cmb_arrondissement.setEditText("")
            else:
                self.cmb_arrondissement.addItem("— Non renseigné —", None)
                self.cmb_arrondissement.setEnabled(False)

        self.cmb_region.currentIndexChanged.connect(_on_region_changed)
        self.cmb_departement.currentIndexChanged.connect(_on_departement_changed)

        self.spin_stock = QDoubleSpinBox()
        self.spin_stock.setRange(0, 50_000_000)
        self.spin_stock.setSingleStep(5000)
        self.spin_stock.setValue(500_000)
        self.spin_stock.setSuffix(" FCFA")

        self.spin_cycle = QSpinBox()
        self.spin_cycle.setRange(1, 90)
        self.spin_cycle.setValue(7)
        self.spin_cycle.setSuffix(" jours")

        self.spin_seuil = QDoubleSpinBox()
        self.spin_seuil.setRange(0.05, 0.90)
        self.spin_seuil.setSingleStep(0.05)
        self.spin_seuil.setValue(0.20)
        self.spin_seuil.setDecimals(2)

        form.addRow("Agent:", agent_row)
        form.addRow("Opérateur:", self.cmb_operateur)
        form.addRow("N° commercial:", self.txt_numero_commercial)
        form.addRow("Région:", self.cmb_region)
        form.addRow("Département:", self.cmb_departement)
        form.addRow("Arrondissement:", self.cmb_arrondissement)
        form.addRow("Ville:", self.txt_ville)
        form.addRow("Quartier:", self.txt_quartier)
        form.addRow("Stock initial:", self.spin_stock)
        form.addRow("Cycle de réappro:", self.spin_cycle)
        form.addRow("Seuil d'alerte (0-1):", self.spin_seuil)
        layout.addLayout(form)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setObjectName("btn_flat")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("✅  Démarrer le cycle")
        btn_ok.setObjectName("btn_success")
        btn_ok.clicked.connect(self._valider)
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_ok)
        layout.addLayout(btn_bar)

    def _recharger_agents(self):
        self.cmb_agent.clear()
        agents = [u for u in db.get_all_users() if u["role"] == "agent" and u["is_active"]]
        for a in agents:
            self.cmb_agent.addItem(f"{a['full_name']} ({a['username']})", a["id"])
        if not agents:
            self.cmb_agent.addItem("Aucun agent trouvé — cliquez sur '➕ Nouvel agent'", None)

    def _creer_agent(self):
        dlg = NouvelAgentDialog(self)
        if dlg.exec_() != QDialog.Accepted:
            return
        v = dlg.get_values()
        try:
            new_id = db.creer_compte_agent(
                username=v["username"], password=v["password"],
                full_name=v["full_name"], email=v["email"],
                created_by=self.parent().user_session["id"] if hasattr(self.parent(), "user_session") else None,
            )
        except ValueError as e:
            QMessageBox.warning(self, "Erreur", str(e))
            return
        self._recharger_agents()
        idx = self.cmb_agent.findData(new_id)
        if idx >= 0:
            self.cmb_agent.setCurrentIndex(idx)
        QMessageBox.information(self, "Succès", f"Compte agent '{v['username']}' créé.")

    def _valider(self):
        if self.cmb_agent.currentData() is None:
            QMessageBox.warning(self, "Erreur", "Aucun agent sélectionnable. Créez d'abord un utilisateur de rôle 'agent'.")
            return
        if not self.txt_ville.text().strip():
            QMessageBox.warning(self, "Erreur", "La ville est obligatoire (utilisée pour le matching de redistribution).")
            return
        self.accept()

    def get_values(self) -> dict:
        arrondissement = self.cmb_arrondissement.currentText().strip()
        if arrondissement.startswith("— "):
            arrondissement = ""
        return {
            "user_id": self.cmb_agent.currentData(),
            "operateur": self.cmb_operateur.currentText(),
            "numero_commercial": self.txt_numero_commercial.text().strip() or None,
            "ville": self.txt_ville.text().strip(),
            "quartier": self.txt_quartier.text().strip(),
            "region": self.cmb_region.currentData(),
            "departement": self.cmb_departement.currentData(),
            "arrondissement": arrondissement or None,
            "stock_initial": self.spin_stock.value(),
            "cycle_jours": self.spin_cycle.value(),
            "seuil_alerte_pct": self.spin_seuil.value(),
        }


class ApprovisionnementDialog(QDialog):
    """Permet à un agent de déclarer lui-même le montant d'approvisionnement
    qu'il vient de recevoir — démarre son tout premier cycle de stock s'il
    n'en a pas encore (juste après son inscription), ou en ouvre un nouveau
    si un fournisseur vient de le réapprovisionner. Les infos saisies ici
    (opérateur, montant) sont écrites dans le même journal de mouvements
    (stock_mouvements) que les imports CSV de prédiction — donc
    automatiquement cohérentes avec eux, pas de double saisie séparée à
    faire concorder manuellement."""

    def __init__(self, operateur_actuel: str = None, ville_actuelle: str = None,
                 quartier_actuel: str = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Déclarer mon approvisionnement")
        self.setMinimumWidth(380)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        lbl_info = QLabel(
            "Indiquez le montant que vous venez de recevoir de votre "
            "fournisseur. Le stock restant et vos ventes de la semaine "
            "seront automatiquement recalculés à partir de ce montant."
        )
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        form = QFormLayout()
        form.setSpacing(10)

        self.cmb_operateur = QComboBox()
        self.cmb_operateur.addItems(OPERATORS)
        if operateur_actuel and operateur_actuel in OPERATORS:
            self.cmb_operateur.setCurrentText(operateur_actuel)

        self.txt_ville = QLineEdit(ville_actuelle or "")
        self.txt_ville.setPlaceholderText("ex. Maroua")
        self.txt_quartier = QLineEdit(quartier_actuel or "")
        self.txt_quartier.setPlaceholderText("Optionnel")

        self.spin_montant = QDoubleSpinBox()
        self.spin_montant.setRange(1000, 10_000_000)
        self.spin_montant.setSingleStep(5000)
        self.spin_montant.setValue(100_000)
        self.spin_montant.setSuffix(" FCFA")

        form.addRow("Opérateur:", self.cmb_operateur)
        form.addRow("Ville:", self.txt_ville)
        form.addRow("Quartier:", self.txt_quartier)
        form.addRow("Montant reçu:", self.spin_montant)
        layout.addLayout(form)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setObjectName("btn_flat")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("✅  Déclarer")
        btn_ok.setObjectName("btn_success")
        btn_ok.clicked.connect(self._valider)
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_ok)
        layout.addLayout(btn_bar)

    def _valider(self):
        if not self.txt_ville.text().strip():
            QMessageBox.warning(self, "Champ requis", "La ville est obligatoire.")
            return
        self.accept()

    def get_values(self) -> dict:
        return {
            "operateur": self.cmb_operateur.currentText(),
            "ville": self.txt_ville.text().strip(),
            "quartier": self.txt_quartier.text().strip() or None,
            "montant": self.spin_montant.value(),
        }


class VenteDialog(QDialog):
    """Enregistrer une vente de crédit d'un agent commercial à un client.
    Le numéro du client peut être saisi (si connu) ou laissé vide : un
    numéro fictif plausible est alors généré/réutilisé automatiquement,
    tant que l'agent ne fait pas encore remonter le vrai numéro opérateur."""

    def __init__(self, agents: list, agent_stock_id_preselectionne=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Enregistrer une vente")
        self.setMinimumWidth(380)
        self.setModal(True)
        self._agents = agents
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(10)

        self.cmb_agent = QComboBox()
        for a in agents:
            label = f"{a['full_name']} — {a['operateur']} ({a.get('numero_commercial') or 'sans n° commercial'})"
            self.cmb_agent.addItem(label, a["id"])
        if agent_stock_id_preselectionne is not None:
            idx = self.cmb_agent.findData(agent_stock_id_preselectionne)
            if idx >= 0:
                self.cmb_agent.setCurrentIndex(idx)

        self.spin_montant = QDoubleSpinBox()
        self.spin_montant.setRange(100, 5_000_000)
        self.spin_montant.setSingleStep(500)
        self.spin_montant.setValue(5000)
        self.spin_montant.setSuffix(" FCFA")

        self.txt_client = QLineEdit()
        self.txt_client.setPlaceholderText("Optionnel — laissez vide pour générer automatiquement")

        form.addRow("Agent commercial:", self.cmb_agent)
        form.addRow("Montant vendu:", self.spin_montant)
        form.addRow("N° du client:", self.txt_client)
        layout.addLayout(form)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setObjectName("btn_flat")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("✅  Enregistrer la vente")
        btn_ok.setObjectName("btn_success")
        btn_ok.clicked.connect(self.accept)
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_ok)
        layout.addLayout(btn_bar)

    def get_values(self) -> dict:
        return {
            "agent_stock_id": self.cmb_agent.currentData(),
            "montant": self.spin_montant.value(),
            "numero_client_fictif": self.txt_client.text().strip() or None,
        }


class ClientsAgentDialog(QDialog):
    """Vue des clients (fictifs, en attendant l'intégration API opérateur)
    servis par un agent commercial, et de son rythme de vente jour / semaine
    / mois — la donnée dont le fournisseur a besoin pour bien calibrer le
    prochain réapprovisionnement."""

    def __init__(self, agent: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Clients de {agent['full_name']} — {agent['operateur']}")
        self.setMinimumSize(600, 480)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        lbl_numero = QLabel(f"N° commercial : {agent.get('numero_commercial') or '—'}  |  "
                             f"Opérateur : {agent['operateur']}")
        lbl_numero.setObjectName("subtitle")
        layout.addWidget(lbl_numero)

        resume = ac.resume_ventes_agent(agent["id"])
        cards = QHBoxLayout()
        for titre, valeur in [
            ("Aujourd'hui", _fmt_fcfa(resume["vendu_aujourdhui"])),
            ("7 derniers jours", _fmt_fcfa(resume["vendu_7_derniers_jours"])),
            ("31 derniers jours", _fmt_fcfa(resume["vendu_31_derniers_jours"])),
            ("Clients distincts", str(resume["nb_clients_distincts"])),
        ]:
            box = QFrame()
            box.setStyleSheet(f"QFrame {{ background-color: {COLORS['bg_card']}; "
                               f"border: 1px solid {COLORS['border']}; border-radius: 6px; padding: 6px; }}")
            v = QVBoxLayout(box)
            lt = QLabel(titre); lt.setStyleSheet(f"color:{COLORS['text_muted']}; font-size:8pt;")
            lv = QLabel(valeur); lv.setStyleSheet(f"color:{COLORS['text_light']}; font-weight:bold;")
            v.addWidget(lt); v.addWidget(lv)
            cards.addWidget(box)
        layout.addLayout(cards)

        table = QTableWidget()
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["N° client (fictif)", "Nb achats", "Total acheté", "Dernière vente"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        clients = ac.get_clients_fictifs_agent(agent["id"])
        table.setRowCount(len(clients))
        for row, cl in enumerate(clients):
            valeurs = [cl["numero_client_fictif"], str(cl["nb_achats"]),
                       _fmt_fcfa(cl["total_achats"]), (cl["derniere_vente"] or "—")[:19]]
            for col, val in enumerate(valeurs):
                table.setItem(row, col, QTableWidgetItem(val))
        layout.addWidget(table)

        note = QLabel("Numéros générés automatiquement (MVP sans accès à l'API opérateur) — "
                       "servent à simuler et tester la chaîne vente → stock → prévision.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        layout.addWidget(note)

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close)


class StockRedistributionPage(QWidget):
    def __init__(self, user_session: dict, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self._dernieres_propositions = []
        self._dernieres_recommandations_financement = []
        self._setup_ui()

    # ── Construction UI ──────────────────────────────────────────────────
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        lbl_title = QLabel("📦 Stock Agents & Redistribution")
        lbl_title.setObjectName("title")
        layout.addWidget(lbl_title)

        lbl_sub = QLabel(
            "Suivi du stock de crédit Mobile Money des agents commerciaux — MVP saisie manuelle / "
            "import CSV, en attendant l'intégration API avec les opérateurs."
        )
        lbl_sub.setObjectName("subtitle")
        lbl_sub.setWordWrap(True)
        layout.addWidget(lbl_sub)

        # ── Barre d'actions ──────────────────────────────────────────────
        actions = QHBoxLayout()
        btn_refresh = QPushButton("🔄  Actualiser")
        btn_refresh.clicked.connect(self.refresh)
        btn_nouveau = QPushButton("➕  Nouveau cycle de stock")
        btn_nouveau.setObjectName("btn_secondary")
        btn_nouveau.clicked.connect(self._nouveau_cycle)
        btn_vente = QPushButton("🧾  Enregistrer une vente")
        btn_vente.setObjectName("btn_secondary")
        btn_vente.clicked.connect(self._enregistrer_vente)
        btn_import = QPushButton("📥  Importer CSV")
        btn_import.clicked.connect(self._importer_csv)
        btn_template = QPushButton("📄  Modèle CSV")
        btn_template.setObjectName("btn_flat")
        btn_template.clicked.connect(self._telecharger_template)
        btn_export = QPushButton("📤  Exporter situation")
        btn_export.setObjectName("btn_flat")
        btn_export.clicked.connect(self._exporter_csv)
        btn_redist = QPushButton("🤖  Générer les redistributions")
        btn_redist.setObjectName("btn_success")
        btn_redist.clicked.connect(self._generer_redistributions)
        for b in [btn_refresh, btn_nouveau, btn_vente, btn_import, btn_template, btn_export, btn_redist]:
            actions.addWidget(b)
        actions.addStretch()
        layout.addLayout(actions)

        # ── Cartes de synthèse ───────────────────────────────────────────
        cards_layout = QHBoxLayout()
        self.lbl_card_total_agents = self._make_stat_card("Agents suivis", "0")
        self.lbl_card_a_risque = self._make_stat_card("En risque de rupture", "0", COLORS["danger"])
        self.lbl_card_surplus = self._make_stat_card("En surplus", "0", COLORS["accent"])
        self.lbl_card_propositions = self._make_stat_card("Redistributions en attente", "0", COLORS["warning"])
        for card in [self.lbl_card_total_agents, self.lbl_card_a_risque,
                     self.lbl_card_surplus, self.lbl_card_propositions]:
            cards_layout.addWidget(card)
        layout.addLayout(cards_layout)

        # ── Modèle IA de prévision d'approvisionnement des agents ────────
        grp_forecast = QGroupBox("🧠  Modèle de Prévision d'Approvisionnement des Agents")
        forecast_layout = QVBoxLayout(grp_forecast)
        lbl_forecast_info = QLabel(
            "Modèle ML entraîné sur l'historique réel de ventes des agents (déclarations "
            "CSV / saisie manuelle) pour affiner la prévision du volume de vente et le risque "
            "de rupture avant le prochain réapprovisionnement. Tant qu'il n'est pas encore "
            "entraîné (données insuffisantes), le système continue de fonctionner sur les "
            "règles métier seules — aucune interruption de service."
        )
        lbl_forecast_info.setWordWrap(True)
        lbl_forecast_info.setStyleSheet(f"color: {COLORS['text_muted']};")
        forecast_layout.addWidget(lbl_forecast_info)

        self.lbl_forecast_status = QLabel()
        self.lbl_forecast_status.setWordWrap(True)
        self.lbl_forecast_status.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; border-radius: 5px; "
            f"padding: 8px; font-family: Consolas, monospace;"
        )
        forecast_layout.addWidget(self.lbl_forecast_status)

        row_forecast_btn = QHBoxLayout()
        self.btn_train_forecast = QPushButton("🚀  Entraîner le Modèle de Prévision")
        self.btn_train_forecast.setObjectName("btn_secondary")
        self.btn_train_forecast.clicked.connect(self._train_forecast_model)
        row_forecast_btn.addWidget(self.btn_train_forecast)
        row_forecast_btn.addStretch()
        forecast_layout.addLayout(row_forecast_btn)
        layout.addWidget(grp_forecast)
        self._refresh_forecast_status()

        # ── Onglets : situation du stock / redistributions proposées ────
        tabs = QTabWidget()

        onglet_stock = QWidget()
        v1 = QVBoxLayout(onglet_stock)
        self.table_stock = QTableWidget()
        self.table_stock.setColumnCount(10)
        self.table_stock.setHorizontalHeaderLabels(
            ["Agent", "Opérateur", "N° commercial", "Ville", "Quartier", "Stock actuel",
             "% restant", "Prochain réappro", "Risque de rupture", "Clients"])
        self.table_stock.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_stock.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_stock.setSelectionBehavior(QAbstractItemView.SelectRows)
        v1.addWidget(self.table_stock)
        tabs.addTab(onglet_stock, "📊 Situation du stock")

        onglet_redist = QWidget()
        v2 = QVBoxLayout(onglet_redist)
        self.table_redist = QTableWidget()
        self.table_redist.setColumnCount(6)
        self.table_redist.setHorizontalHeaderLabels(
            ["De (surplus)", "Vers (déficit)", "Montant proposé", "Motif", "Statut", "Action"])
        self.table_redist.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_redist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        v2.addWidget(self.table_redist)
        tabs.addTab(onglet_redist, "🔁 Redistributions")

        # ── Onglet : vue fournisseur (combinaison de modèles IA) ─────────
        onglet_financement = QWidget()
        v3 = QVBoxLayout(onglet_financement)
        lbl_financement_sub = QLabel(
            "Combine la prévision hybride règles + ML (historique de ventes) avec le taux de "
            "satisfaction de la demande client (demandes non servies faute de stock) pour "
            "recommander, agent par agent, le montant à fournir au prochain cycle — sans "
            "surplus (argent immobilisé) ni déficit (agent en rupture)."
        )
        lbl_financement_sub.setObjectName("subtitle")
        lbl_financement_sub.setWordWrap(True)
        v3.addWidget(lbl_financement_sub)

        actions_fin = QHBoxLayout()
        btn_recalculer = QPushButton("🤖  Recalculer les recommandations")
        btn_recalculer.setObjectName("btn_success")
        btn_recalculer.clicked.connect(self._recalculer_financement)
        btn_export_fin = QPushButton("📤  Exporter pour le fournisseur")
        btn_export_fin.setObjectName("btn_flat")
        btn_export_fin.clicked.connect(self._exporter_financement)
        actions_fin.addWidget(btn_recalculer)
        actions_fin.addWidget(btn_export_fin)
        actions_fin.addStretch()
        v3.addLayout(actions_fin)

        cards_fin = QHBoxLayout()
        self.lbl_card_total_a_injecter = self._make_stat_card("Total à injecter", "0 FCFA", COLORS["warning"])
        self.lbl_card_fin_deficit = self._make_stat_card("Agents en déficit", "0", COLORS["danger"])
        self.lbl_card_fin_surplus = self._make_stat_card("Agents en surplus", "0", COLORS["accent"])
        self.lbl_card_fin_equilibre = self._make_stat_card("Agents équilibrés", "0", COLORS["primary"])
        for card in [self.lbl_card_total_a_injecter, self.lbl_card_fin_deficit,
                     self.lbl_card_fin_surplus, self.lbl_card_fin_equilibre]:
            cards_fin.addWidget(card)
        v3.addLayout(cards_fin)

        self.table_financement = QTableWidget()
        self.table_financement.setColumnCount(9)
        self.table_financement.setHorizontalHeaderLabels(
            ["Agent", "Opérateur", "Stock actuel", "Ventes prévues (P90)", "Taux satisfaction demande",
             "Demande réelle estimée", "Montant recommandé", "À injecter", "Statut"])
        self.table_financement.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_financement.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_financement.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_financement.setToolTip(
            "Survolez une ligne : le détail du calcul (modèle utilisé, correction appliquée) "
            "est accessible via le clic droit → 'Voir le détail'."
        )
        self.table_financement.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_financement.customContextMenuRequested.connect(self._menu_contextuel_financement)
        v3.addWidget(self.table_financement)
        tabs.addTab(onglet_financement, "💰 Financement (vue fournisseur)")

        layout.addWidget(tabs)

    def _make_stat_card(self, titre, valeur, couleur=None):
        couleur = couleur or COLORS["primary"]
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{ background-color: {COLORS['bg_card']}; border: 1px solid {COLORS['border']};
                border-left: 4px solid {couleur}; border-radius: 8px; padding: 5px; }}
        """)
        v = QVBoxLayout(card)
        lbl_t = QLabel(titre)
        lbl_t.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        lbl_v = QLabel(valeur)
        lbl_v.setObjectName("valeur")
        lbl_v.setStyleSheet(f"color: {couleur}; font-size: 20pt; font-weight: bold;")
        v.addWidget(lbl_t)
        v.addWidget(lbl_v)
        card.lbl_valeur = lbl_v
        return card

    # ── Modèle IA de prévision ───────────────────────────────────────────
    def _refresh_forecast_status(self):
        info = forecast.get_forecast_model_info()
        if not info:
            self.lbl_forecast_status.setText(
                f"❌ Aucun modèle entraîné pour l'instant (minimum requis : "
                f"{STOCK_ML_MIN_SAMPLES} échantillons de vente réels).\n"
                f"La prévision utilise uniquement les règles métier en attendant.\n"
                f"Cliquez sur \"Entraîner le Modèle de Prévision\" ci-dessous."
            )
            return
        self.lbl_forecast_status.setText(
            f"✅ Modèle actif — entraîné le {info['trained_at'][:16].replace('T', ' ')}\n"
            f"Échantillons utilisés : {info['n_samples']}   "
            f"Erreur moyenne (MAE) : {_fmt_fcfa(info['mae_fcfa'])}\n"
            f"Utilisé automatiquement en complément des règles métier (source « hybride »)."
        )

    def _train_forecast_model(self):
        reply = QMessageBox.question(
            self, "Confirmation",
            "Entraîner (ou réentraîner) le modèle de prévision d'approvisionnement des "
            "agents commerciaux sur l'historique réel de ventes ?\n\n"
            f"Un minimum de {STOCK_ML_MIN_SAMPLES} échantillons est requis — si les données "
            "sont encore insuffisantes, l'application vous le signalera sans rien modifier.\n"
            "Cela peut prendre quelques secondes.",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        self.btn_train_forecast.setEnabled(False)
        self.btn_train_forecast.setText("⏳ Entraînement en cours...")
        self._forecast_worker = ForecastTrainWorker()
        self._forecast_worker.result_ready.connect(self._on_forecast_train_finished)
        self._forecast_worker.error.connect(self._on_forecast_train_error)
        self._forecast_worker.start()

    def _on_forecast_train_finished(self, metadata):
        self.btn_train_forecast.setEnabled(True)
        self.btn_train_forecast.setText("🚀  Entraîner le Modèle de Prévision")
        self._refresh_forecast_status()

        if metadata is None:
            QMessageBox.warning(
                self, "Données insuffisantes",
                f"⚠️  Pas encore assez de données réelles pour entraîner le modèle "
                f"(minimum {STOCK_ML_MIN_SAMPLES} échantillons).\n\n"
                f"Le système continue de fonctionner sur les règles métier seules. "
                f"Continuez à importer les déclarations de stock (CSV ou saisie manuelle) "
                f"puis réessayez plus tard."
            )
            return

        QMessageBox.information(
            self, "Entraînement terminé",
            f"✅ Modèle de prévision entraîné avec succès !\n\n"
            f"Échantillons utilisés : {metadata['n_samples']}\n"
            f"Erreur moyenne (MAE) : {_fmt_fcfa(metadata['mae_fcfa'])}\n"
            f"Entraîné le : {metadata['trained_at'][:16].replace('T', ' ')}\n\n"
            f"Ce modèle est désormais utilisé automatiquement en complément des règles "
            f"métier pour la prévision du risque de rupture des agents."
        )
        self.refresh()

    def _on_forecast_train_error(self, message: str):
        self.btn_train_forecast.setEnabled(True)
        self.btn_train_forecast.setText("🚀  Entraîner le Modèle de Prévision")
        QMessageBox.critical(self, "Erreur", f"❌ Échec de l'entraînement :\n{message}")

    # ── Données ───────────────────────────────────────────────────────────
    def refresh(self):
        agents = sdb.get_tous_agents_stock(actifs_seulement=True)
        self.table_stock.setRowCount(0)

        nb_risque, nb_surplus = 0, 0
        for a in agents:
            pred = forecast.predict_epuisement(a["id"])
            risque = pred.get("risque_rupture", 0.0)
            pct = round(100 * a["stock_actuel"] / a["stock_initial_cycle"], 1) if a["stock_initial_cycle"] else 0.0
            if risque >= redist.SEUIL_RISQUE_DEFICIT:
                nb_risque += 1
            elif pct / 100 >= redist.SEUIL_SURPLUS_PCT and risque <= redist.SEUIL_RISQUE_SURPLUS_MAX:
                nb_surplus += 1

            row = self.table_stock.rowCount()
            self.table_stock.insertRow(row)
            valeurs = [
                a["full_name"], a["operateur"], a.get("numero_commercial") or "—",
                a["ville"] or "—", a["quartier"] or "—",
                _fmt_fcfa(a["stock_actuel"]), f"{pct} %",
                a["date_prochain_reappro"][:10] if a["date_prochain_reappro"] else "—",
                f"{round(risque * 100)} %",
            ]
            for col, val in enumerate(valeurs):
                item = QTableWidgetItem(str(val))
                if col == 8:
                    if risque >= redist.SEUIL_RISQUE_DEFICIT:
                        item.setForeground(QColor(COLORS["danger"]))
                    elif risque <= redist.SEUIL_RISQUE_SURPLUS_MAX:
                        item.setForeground(QColor(COLORS["accent"]))
                self.table_stock.setItem(row, col, item)

            btn_clients = QPushButton("👥 Clients")
            btn_clients.setObjectName("btn_flat")
            btn_clients.clicked.connect(lambda checked, ag=a: self._voir_clients(ag))
            self.table_stock.setCellWidget(row, 9, btn_clients)

        self.lbl_card_total_agents.lbl_valeur.setText(str(len(agents)))
        self.lbl_card_a_risque.lbl_valeur.setText(str(nb_risque))
        self.lbl_card_surplus.lbl_valeur.setText(str(nb_surplus))

        self._charger_redistributions()
        self._charger_financement()

    def _charger_redistributions(self):
        propositions = sdb.get_redistributions(statut="proposee")
        self.lbl_card_propositions.lbl_valeur.setText(str(len(propositions)))

        self.table_redist.setRowCount(0)
        for p in propositions:
            src = sdb.get_agent_stock(p["agent_source_id"])
            dst = sdb.get_agent_stock(p["agent_destination_id"])
            src_user = next((u for u in db.get_all_users() if u["id"] == src["user_id"]), None) if src else None
            dst_user = next((u for u in db.get_all_users() if u["id"] == dst["user_id"]), None) if dst else None

            row = self.table_redist.rowCount()
            self.table_redist.insertRow(row)
            valeurs = [
                src_user["full_name"] if src_user else "—",
                dst_user["full_name"] if dst_user else "—",
                _fmt_fcfa(p["montant_propose"]),
                p["motif"] or "—",
                p["statut"],
            ]
            for col, val in enumerate(valeurs):
                self.table_redist.setItem(row, col, QTableWidgetItem(str(val)))

            btn_valider = QPushButton("✅ Valider & exécuter")
            btn_valider.setObjectName("btn_success")
            btn_valider.clicked.connect(lambda checked, rid=p["id"]: self._valider_redistribution(rid))
            self.table_redist.setCellWidget(row, 5, btn_valider)

    def _charger_financement(self):
        """Recalcule et affiche la vue fournisseur (financement_agents.py) —
        combinaison prévision hybride règles+ML + correction de demande
        censurée par le taux de satisfaction client."""
        recommandations = fin.recommandations_financement_tous_agents()
        self._dernieres_recommandations_financement = recommandations

        self.table_financement.setRowCount(0)
        for r in recommandations:
            row = self.table_financement.rowCount()
            self.table_financement.insertRow(row)
            valeurs = [
                r["agent_nom"], r["operateur"], _fmt_fcfa(r["stock_actuel"]),
                _fmt_fcfa(r["ventes_prevues_pessimiste"]),
                f"{round(r['taux_satisfaction_30j'] * 100)} %",
                _fmt_fcfa(r["demande_reelle_estimee"]),
                _fmt_fcfa(r["montant_recommande_financement"]),
                _fmt_fcfa(r["montant_a_injecter"]),
                r["statut_financement"].capitalize(),
            ]
            couleur = {"deficit": COLORS["danger"], "surplus": COLORS["accent"],
                       "equilibre": COLORS["primary"]}.get(r["statut_financement"])
            for col, val in enumerate(valeurs):
                item = QTableWidgetItem(str(val))
                if col == 8 and couleur:
                    item.setForeground(QColor(couleur))
                self.table_financement.setItem(row, col, item)

        synth = fin.synthese_besoin_financement()
        self.lbl_card_total_a_injecter.lbl_valeur.setText(_fmt_fcfa(synth["total_a_injecter"]))
        self.lbl_card_fin_deficit.lbl_valeur.setText(str(synth["nb_agents_deficit"]))
        self.lbl_card_fin_surplus.lbl_valeur.setText(str(synth["nb_agents_surplus"]))
        self.lbl_card_fin_equilibre.lbl_valeur.setText(str(synth["nb_agents_equilibre"]))

    def _recalculer_financement(self):
        self._charger_financement()
        QMessageBox.information(self, "Recommandations recalculées",
                                 "Les recommandations de financement ont été recalculées à partir "
                                 "de l'historique de ventes le plus récent et de la demande non servie.")

    def _menu_contextuel_financement(self, position):
        row = self.table_financement.currentRow()
        recos = getattr(self, "_dernieres_recommandations_financement", [])
        if row < 0 or row >= len(recos):
            return
        r = recos[row]
        menu = QMenu(self)
        action_detail = menu.addAction("🔍  Voir le détail du calcul")
        chosen = menu.exec_(self.table_financement.viewport().mapToGlobal(position))
        if chosen == action_detail:
            QMessageBox.information(
                self, f"Détail — {r['agent_nom']}",
                f"Modèle de prévision : {r['source_prevision']}\n"
                f"Ventes prévues (médiane) : {_fmt_fcfa(r['ventes_prevues_mediane'])}\n"
                f"Ventes prévues (scénario prudent P90) : {_fmt_fcfa(r['ventes_prevues_pessimiste'])}\n"
                f"Taux de satisfaction de la demande (30j) : {round(r['taux_satisfaction_30j']*100)} % "
                f"({r['nb_demandes_observees']} demande(s) observée(s))\n"
                f"Facteur de correction (demande censurée) : x{r['facteur_correction_demande_censuree']}\n"
                f"Demande réelle estimée : {_fmt_fcfa(r['demande_reelle_estimee'])}\n"
                f"Montant recommandé pour le prochain cycle : {_fmt_fcfa(r['montant_recommande_financement'])}\n"
                f"Stock actuel : {_fmt_fcfa(r['stock_actuel'])}\n"
                f"Montant à injecter : {_fmt_fcfa(r['montant_a_injecter'])}\n\n"
                f"{r['explication']}"
            )

    def _exporter_financement(self):
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter les recommandations de financement",
            str(DATA_DIR / f"recommandations_financement_{datetime.now().strftime('%Y%m%d')}.csv"),
            "Fichiers CSV (*.csv)")
        if not chemin:
            return
        import csv as _csv
        recos = getattr(self, "_dernieres_recommandations_financement", None) or fin.recommandations_financement_tous_agents()
        with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
            writer = _csv.writer(f, delimiter=";")
            writer.writerow(["agent", "operateur", "ville", "stock_actuel", "ventes_prevues_mediane",
                              "ventes_prevues_pessimiste", "taux_satisfaction_30j", "demande_reelle_estimee",
                              "montant_recommande_financement", "montant_a_injecter", "statut_financement"])
            for r in recos:
                writer.writerow([r["agent_nom"], r["operateur"], r.get("ville") or "", r["stock_actuel"],
                                  r["ventes_prevues_mediane"], r["ventes_prevues_pessimiste"],
                                  r["taux_satisfaction_30j"], r["demande_reelle_estimee"],
                                  r["montant_recommande_financement"], r["montant_a_injecter"],
                                  r["statut_financement"]])
        db.log_audit(self.user_session["id"], "FINANCEMENT_EXPORT_CSV",
                      details=f"Export des recommandations de financement vers {chemin}")
        QMessageBox.information(self, "Export terminé", f"Recommandations exportées :\n{chemin}")

    # ── Actions ──────────────────────────────────────────────────────────
    def _voir_clients(self, agent: dict):
        dlg = ClientsAgentDialog(agent, self)
        dlg.exec_()

    def _enregistrer_vente(self):
        agents = sdb.get_tous_agents_stock(actifs_seulement=True)
        if not agents:
            QMessageBox.warning(self, "Erreur", "Aucun agent avec un cycle de stock actif. "
                                                 "Créez d'abord un cycle via '➕ Nouveau cycle de stock'.")
            return
        dlg = VenteDialog(agents, parent=self)
        if dlg.exec_() != QDialog.Accepted:
            return
        v = dlg.get_values()
        if v["agent_stock_id"] is None or v["montant"] <= 0:
            QMessageBox.warning(self, "Erreur", "Agent et montant sont obligatoires.")
            return
        try:
            resultat = ac.enregistrer_vente_agent(
                v["agent_stock_id"], v["montant"],
                numero_client_fictif=v["numero_client_fictif"],
                source="manuel",
            )
        except ValueError as e:
            QMessageBox.critical(self, "Erreur", str(e))
            return
        db.log_audit(self.user_session["id"], "VENTE_CREDIT_ENREGISTREE",
                      details=f"{_fmt_fcfa(v['montant'])} vendus à {resultat['numero_client_fictif']} "
                              f"(agent_stock_id={v['agent_stock_id']})")
        msg = f"Vente de {_fmt_fcfa(v['montant'])} enregistrée pour le client {resultat['numero_client_fictif']}."
        if resultat["alerte_seuil_franchi"]:
            msg += "\n\n⚠️ Attention : le seuil d'alerte de stock est franchi pour cet agent."
        QMessageBox.information(self, "Vente enregistrée", msg)
        self.refresh()

    def _nouveau_cycle(self):
        dlg = NouveauCycleDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            v = dlg.get_values()
            sdb.creer_ou_maj_agent_stock(
                user_id=v["user_id"], operateur=v["operateur"], ville=v["ville"],
                quartier=v["quartier"], stock_initial=v["stock_initial"],
                cycle_jours=v["cycle_jours"], seuil_alerte_pct=v["seuil_alerte_pct"],
                numero_commercial=v["numero_commercial"], departement=v.get("departement"),
                region=v.get("region"), arrondissement=v.get("arrondissement"),
            )
            db.log_audit(self.user_session["id"], "STOCK_CYCLE_DEMARRE",
                          details=f"Cycle de {_fmt_fcfa(v['stock_initial'])} démarré pour l'agent {v['user_id']}")
            QMessageBox.information(self, "Succès", "Cycle de stock démarré.")
            self.refresh()

    def _importer_csv(self):
        chemin, _ = QFileDialog.getOpenFileName(self, "Importer un CSV de mouvements de stock",
                                                 str(DATA_DIR), "Fichiers CSV (*.csv)")
        if not chemin:
            return
        try:
            rapport = csv_import.importer_csv_stock_auto(chemin, importateur_user_id=self.user_session["id"])
        except Exception as e:
            QMessageBox.critical(self, "Erreur d'import", str(e))
            return

        msg = (f"{rapport['lignes_importees']} / {rapport['lignes_traitees']} ligne(s) importée(s).\n\n")
        if rapport["erreurs"]:
            msg += f"{len(rapport['erreurs'])} erreur(s) :\n"
            for err in rapport["erreurs"][:10]:
                msg += f"  • Ligne {err['ligne']} : {err['erreur']}\n"
            if len(rapport["erreurs"]) > 10:
                msg += f"  … et {len(rapport['erreurs']) - 10} autre(s)."
        db.log_audit(self.user_session["id"], "STOCK_IMPORT_CSV",
                      details=f"{rapport['lignes_importees']} ligne(s) importée(s) depuis {chemin}")
        QMessageBox.information(self, "Import terminé", msg)
        self.refresh()

    def _telecharger_template(self):
        chemin, _ = QFileDialog.getSaveFileName(self, "Enregistrer le modèle CSV",
                                                 str(DATA_DIR / "modele_stock.csv"), "Fichiers CSV (*.csv)")
        if not chemin:
            return
        csv_import.generer_template_csv(chemin)
        QMessageBox.information(self, "Modèle généré", f"Modèle CSV enregistré :\n{chemin}")

    def _exporter_csv(self):
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter la situation du stock",
            str(DATA_DIR / f"situation_stock_{datetime.now().strftime('%Y%m%d')}.csv"),
            "Fichiers CSV (*.csv)")
        if not chemin:
            return
        csv_import.exporter_situation_stock_csv(chemin)
        QMessageBox.information(self, "Export terminé", f"Situation exportée :\n{chemin}")

    def _generer_redistributions(self):
        propositions = redist.proposer_redistributions()
        db.log_audit(self.user_session["id"], "REDISTRIBUTIONS_GENEREES",
                      details=f"{len(propositions)} proposition(s) générée(s)")
        if not propositions:
            QMessageBox.information(self, "Redistribution",
                                     "Aucune redistribution nécessaire pour le moment "
                                     "(pas d'agent en déficit, ou pas de surplus disponible dans la même zone).")
        else:
            QMessageBox.information(self, "Redistribution",
                                     f"{len(propositions)} proposition(s) de redistribution générée(s). "
                                     f"Voir l'onglet 'Redistributions' pour validation.")
        self.refresh()

    def _valider_redistribution(self, redistribution_id: int):
        reponse = QMessageBox.question(
            self, "Confirmer la redistribution",
            "Confirmez-vous le transfert de stock entre ces deux agents ?\n"
            "Cette action est immédiate et irréversible.",
            QMessageBox.Yes | QMessageBox.No)
        if reponse != QMessageBox.Yes:
            return
        resultat = sdb.valider_et_executer_redistribution(redistribution_id, admin_id=self.user_session["id"])
        if resultat.get("deja_executee"):
            QMessageBox.information(self, "Info", "Cette redistribution avait déjà été exécutée.")
        else:
            QMessageBox.information(self, "Succès",
                                     f"{_fmt_fcfa(resultat['montant_transfere'])} transférés avec succès.")
        self.refresh()
