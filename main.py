# =============================================================================
# CréditScore AI Cameroun - Application Principale PyQt5
# Version 2.0 | Rôles: admin/agent, client_user, partenaire
# =============================================================================
import sys
import os
import json
import uuid
import shutil
import logging
from pathlib import Path
from datetime import datetime, timedelta
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *
from PyQt5.QtPrintSupport import QPrinter, QPrintDialog

import database as db
import ml_engine as ml
import ml_model
import data_generator as gen
import stock_database as sdb
import agents_commerciaux as ac
import csv_stock_import as csv_import
import csv_transactions_import as tx_import
import demand_forecast as forecast
import financement_agents as fin_agents
import id_vision
from ui_components import (get_stylesheet, StatCard, ScoreGauge as _ScoreGaugeBase, LoadingOverlay)
from ui_stock import StockRedistributionPage, ForecastTrainWorker, VenteDialog, CsvPredictionImportWorker, ApprovisionnementDialog

# Patch StatCard pour ajouter la méthode retranslate (mise à jour titre/sous-titre)
def _statcard_retranslate(self, new_title: str, new_subtitle: str):
    """Met à jour le titre et le sous-titre d'une StatCard lors du changement de langue."""
    labels = self.findChildren(QLabel)
    if labels:
        # Conventionnellement, StatCard crée: [lbl_title, lbl_value, lbl_subtitle]
        if len(labels) >= 3:
            labels[0].setText(new_title)
            labels[2].setText(new_subtitle)
        elif len(labels) == 2:
            labels[0].setText(new_title)
            labels[1].setText(new_subtitle)
        elif len(labels) == 1:
            labels[0].setText(new_title)

StatCard.retranslate = _statcard_retranslate
from config import (APP_NAME, APP_VERSION, COLORS, OPERATORS, CURRENCY,
                    SCORE_CATEGORIES, TRANSACTION_TYPES, REPORTS_DIR,
                    DATA_DIR, STOCK_ML_MIN_SAMPLES, PHOTOS_DIR, DOCS_ID_DIR,
                    NB_TEMOINS_REQUIS,
                    DEPARTEMENTS_CAMEROUN, DEPARTEMENTS_CAMEROUN_PAR_REGION,
                    REGIONS_CAMEROUN, ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT)


# ─── ScoreGauge corrigée (texte bien centré, non coupé par l'arc) ─────────────
class ScoreGauge(_ScoreGaugeBase):
    """Surcharge de ScoreGauge pour corriger le positionnement du texte."""

    def __init__(self, score=0, parent=None):
        super().__init__(score, parent)
        self.setMinimumSize(200, 200)

    def paintEvent(self, event):
        from PyQt5.QtGui import QPainter, QFont, QPen, QColor, QConicalGradient
        from PyQt5.QtCore import QRectF
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w, h = self.width(), self.height()
        size = min(w, h)
        margin = 14
        # Centrer le carré de dessin
        x0 = (w - size) // 2 + margin
        y0 = (h - size) // 2 + margin
        side = size - 2 * margin

        rect = QRectF(x0, y0, side, side)

        # Score et couleur
        score = getattr(self, '_score', 0) or getattr(self, 'score', 0)
        color_hex = next(
            (col for cat, (lo, hi, col) in SCORE_CATEGORIES.items() if lo <= score <= hi),
            COLORS.get("text_muted", "#888888")
        )
        color = QColor(color_hex)

        # Arc de fond
        pen_bg = QPen(QColor(COLORS.get("bg_input", "#1C2128")), 14, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen_bg)
        painter.drawArc(rect, 225 * 16, -270 * 16)

        # Arc de progression
        angle = int(-270 * (score / 1000) * 16)
        pen_fg = QPen(color, 14, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen_fg)
        painter.drawArc(rect, 225 * 16, angle)

        # Zone centrale RÉDUITE pour que le texte ne touche pas l'arc
        inner_margin = 22
        inner_rect = QRectF(x0 + inner_margin, y0 + inner_margin,
                            side - 2 * inner_margin, side - 2 * inner_margin)
        center_x = inner_rect.center().x()
        center_y = inner_rect.center().y()

        # Score (grand chiffre)
        painter.setPen(QPen(color))
        font_score = QFont("Arial", max(int(side * 0.20), 18), QFont.Bold)
        painter.setFont(font_score)
        fm_s = painter.fontMetrics()
        score_text = str(score)
        tw_s = fm_s.horizontalAdvance(score_text)
        th_s = fm_s.height()
        painter.drawText(int(center_x - tw_s / 2), int(center_y - 4), score_text)

        # Sous-texte "/1000"
        painter.setPen(QPen(QColor(COLORS.get("text_muted", "#8B949E"))))
        font_sub = QFont("Arial", max(int(side * 0.07), 9))
        painter.setFont(font_sub)
        fm_sub = painter.fontMetrics()
        sub_text = "/ 1000"
        tw_sub = fm_sub.horizontalAdvance(sub_text)
        painter.drawText(int(center_x - tw_sub / 2), int(center_y + th_s * 0.6), sub_text)

        # Catégorie (en bas du cercle, à l'extérieur)
        cat = next((cat for cat, (lo, hi, col) in SCORE_CATEGORIES.items() if lo <= score <= hi), "—")
        font_cat = QFont("Arial", max(int(side * 0.065), 8), QFont.Bold)
        painter.setFont(font_cat)
        painter.setPen(QPen(color))
        fm_cat = painter.fontMetrics()
        tw_cat = fm_cat.horizontalAdvance(cat)
        painter.drawText(int(center_x - tw_cat / 2), int(y0 + side + margin - 2), cat)

        painter.end()

    def set_score(self, score):
        self._score = score
        try:
            self.score = score
        except Exception:
            pass
        self.update()


# =============================================================================
# ══════════════════════  SYSTÈME DE TRADUCTION  ══════════════════════════════
# =============================================================================

TRANSLATIONS = {
    "fr": {
        # Connexion
        "login_title": "Connexion",
        "login_sub": "Scoring Crédit IA — Plateforme Multi-Rôles",
        "login_btn_username": "👤  Nom d'utilisateur",
        "login_btn_email": "✉️  Adresse e-mail",
        "login_group": "Identification",
        "login_user_lbl": "Utilisateur:",
        "login_user_ph": "Nom d'utilisateur",
        "login_pwd": "Mot de passe:",
        "login_pwd_ph": "Mot de passe",
        "login_btn": "  🔐  SE CONNECTER",
        "login_empty": "Veuillez remplir tous les champs.",
        "login_auth": "Authentification en cours...",
        "login_error": "❌ Identifiants incorrects.",
        "login_locked": "🔒 Compte bloqué jusqu'à",
        # Navigation admin
        "nav_dashboard": "Tableau de Bord",
        "nav_clients": "Clients",
        "nav_scoring": "Scoring IA",
        "nav_partenaires": "Partenaires",
        "nav_messages": "Messages",
        "nav_settings": "Paramètres",
        "nav_logout": "🚪  Déconnexion",
        # Navigation client
        "nav_score": "Mon Score",
        "nav_transactions": "Mes Transactions",
        "nav_message": "Demander Rapport",
        "nav_inbox": "Messages Reçus",
        "nav_rapport": "Mon Rapport PDF",
        # Dashboard
        "dashboard_title": "📊 Tableau de Bord",
        "stat_total_clients": "Total Clients",
        "stat_scores": "Scores Calculés",
        "stat_avg": "Score Moyen",
        "stat_partenaires": "Partenaires",
        "stat_credits": "Crédits Approuvés",
        "stat_msgs": "Messages Admin",
        "stat_enregistres": "enregistrés",
        "stat_evaluations": "évaluations",
        "stat_actifs": "actifs",
        "stat_dossiers": "dossiers",
        "stat_non_lus": "non lus",
        "recent_activity": "🕐 Activité Récente",
        # Paramètres
        "settings_title": "⚙️ Paramètres & Administration",
        "tab_demo": "🎲 Démo",
        "tab_users": "👥 Utilisateurs",
        "tab_security": "🔐 Sécurité",
        "tab_audit": "📋 Audit",
        "tab_theme": "🎨 Thème",
        "tab_language": "🌐 Langue",
        "demo_group": "🎲 Données de Démonstration",
        "demo_info": "Génère des clients fictifs avec transactions simulées.",
        "demo_nb": "Nombre de clients:",
        "demo_btn": "🚀  Générer Données Demo",
        "users_title": "👥 Gestion des Utilisateurs du Système",
        "users_clients_tab": "👤 Clients",
        "users_part_tab": "🏦 Partenaires",
        "users_admin_tab": "👑 Administrateurs",
        "users_refresh": "🔄 Rafraîchir tous les utilisateurs",
        "users_cols": ["Identifiant", "Nom Complet", "Email", "Rôle", "Statut", "Dernière Connexion"],
        "security_group_title": "Changer Mon Mot de Passe",
        "security_who": "Ce formulaire modifie le mot de passe de VOTRE compte administrateur",
        "security_old": "Ancien mot de passe:",
        "security_new": "Nouveau mot de passe:",
        "security_confirm": "Confirmer:",
        "security_btn": "🔄 Mettre à Jour",
        "backup_group": "💾 Sauvegarde",
        "backup_btn": "💾  Créer Sauvegarde",
        "audit_cols": ["Date/Heure", "Utilisateur", "Action", "Détails"],
        "audit_refresh": "🔄 Rafraîchir",
        "theme_group": "🎨 Choix du Thème de l'Interface",
        "theme_info": "Choisissez un thème visuel pour personnaliser l'apparence de l'application.\nLe thème sera appliqué immédiatement et sauvegardé pour vos prochaines sessions.",
        "lang_group": "🌐 Choix de la Langue / Language Selection",
        "lang_info": "Choisissez la langue de l'interface. Le contenu sera mis à jour immédiatement.",
        "lang_fr_btn": "🇫🇷  Français",
        "lang_en_btn": "🇬🇧  English",
        "lang_applied": "✅ Langue appliquée : Français",
        "lang_applied_en": "✅ Language applied: English",
        "confirm_demo": "Créer {} clients de démonstration?",
        "demo_success": "✅ {} clients créés!",
        # Boutons page Clients
        "clients_btn_simple": "➕ Client Simple",
        "clients_btn_with_account": "👤 Client avec Compte",
        "clients_btn_delete": "🗑️ Supprimer",
        "clients_delete_title": "Supprimer le client",
        "clients_delete_msg": "Voulez-vous vraiment supprimer {} ?\nToutes ses données (transactions, scores, messages) seront effacées.\nCette action est irréversible.",
        "clients_delete_ok": "✅ Client {} supprimé avec succès.",
        "clients_no_selection": "Sélectionnez d'abord un client dans la liste.",
        # Boutons page Partenaires
        "partenaires_btn_add": "➕ Nouveau Partenaire",
        "partenaires_btn_delete": "🗑️ Supprimer Partenaire",
        "partenaires_delete_title": "Supprimer le partenaire",
        "partenaires_delete_msg": "Voulez-vous vraiment supprimer le partenaire {} ?\nSon compte d'accès sera désactivé.\nCette action est irréversible.",
        "partenaires_delete_ok": "✅ Partenaire {} supprimé avec succès.",
        "partenaires_no_selection": "Sélectionnez d'abord un partenaire dans la liste.",
        # Date remboursement prêt (section clients partenaire)
        "pret_date_remboursement": "Date de remboursement du prêt",
        "pret_client_label": "Client sélectionné",
        "pret_aucun_client": "Aucun client sélectionné",
        "pret_save_date_btn": "💾 Enregistrer date",
        "pret_date_saved": "✅ Date de remboursement enregistrée.",
        # Messages
        "msg_confirm_yes": "Supprimer",
        "msg_cancel": "Annuler",
        # Messages système
        "msg_pwd_mismatch": "Les nouveaux mots de passe ne correspondent pas.",
        "msg_pwd_short": "Minimum 8 caractères.",
        "msg_pwd_wrong": "Ancien mot de passe incorrect.",
        "msg_pwd_ok": "✅ Mot de passe mis à jour!",
        "msg_backup_ok": "✅ Backup créé:\n{}",
        "theme_applied": "✅ Thème « {} » appliqué !\nRedémarrez l'application pour l'enregistrer définitivement.",
        # Scoring
        "scoring_select": "🔍 Sélectionner un Client",
        "score_title": "📊 Mon Score de Crédit",
        "score_calc_btn": "🧠  Calculer Mon Score",
        "score_calc_wait": "⏳ Calcul en cours...",
        "score_card_plafond": "Plafond Crédit",
        "score_card_taux": "Taux Mensuel",
        "score_card_cat": "Catégorie",
        "score_reco_group": "💡 Recommandations pour améliorer votre score",
        "score_comp_group": "📈 Détail des composantes du score",
        "score_comp_cols": ["Composante", "Points obtenus", "Poids"],
        "score_calc_sys": "Calculé par le système",
        "score_no_profile": "Aucun profil client associé à votre compte.",
        # Transactions
        "tx_title": "💳 Historique de Mes Transactions",
        "tx_no_profile": "Aucun profil client associé.",
        "tx_cols": ["Date", "Type", "Montant (FCFA)", "Solde Après", "Opérateur", "Référence"],
        "tx_count": "{} transaction(s) dans votre historique",
        "tx_import_intro": "Pas d'historique Mobile Money ? Importez un fichier de vos paiements/retraits marchands, ou simulez des transactions fictives pour obtenir un premier score indicatif.",
        "tx_import_btn": "📂  Importer CSV/Excel",
        "tx_template_btn": "📄  Télécharger le modèle",
        "tx_simulate_btn": "🎲  Simuler mes transactions",
        "tx_calc_score_btn": "🧠  Calculer mon score",
        "tx_import_dialog_title": "Importer mon historique de transactions",
        "tx_import_dialog_filter": "Fichiers CSV/Excel (*.csv *.xlsx *.xlsm *.xls);;Tous les fichiers (*)",
        "tx_import_error_title": "Erreur d'import",
        "tx_import_success_title": "Import terminé",
        "tx_import_success_msg": "✅ {}/{} ligne(s) importée(s) avec succès.",
        "tx_import_errors_msg": "\n⚠️ {} ligne(s) en erreur (voir détail).",
        "tx_import_errors_detail_title": "Détail des erreurs d'import",
        "tx_template_saved_title": "Modèle enregistré",
        "tx_template_saved_msg": "Le modèle CSV a été enregistré ici :\n{}\n\nRemplissez-le avec l'historique de vos paiements et retraits marchands, puis importez-le.",
        "tx_simulate_dialog_title": "Simuler mes transactions",
        "tx_simulate_dialog_intro": "Générez des paiements et retraits marchands fictifs mais réalistes, répartis sur la période choisie, pour obtenir un score indicatif en attendant d'avoir votre véritable historique.",
        "tx_simulate_nb_paiements": "Nombre de paiements marchands reçus :",
        "tx_simulate_nb_retraits": "Nombre de retraits marchands :",
        "tx_simulate_period": "Sur les derniers (jours) :",
        "tx_simulate_ok_btn": "🎲  Générer",
        "tx_simulate_success_title": "Simulation terminée",
        "tx_simulate_success_msg": "✅ {} transaction(s) fictive(s) générée(s) et ajoutée(s) à votre historique.\n\nVous pouvez maintenant calculer votre score.",
        "tx_after_action_hint": "Rendez-vous dans l'onglet « Mon Score » pour calculer et obtenir votre score à joindre à votre rapport de financement.",
        "tx_score_computing": "⏳ Calcul...",
        # Messages client
        "msg_title": "✉️ Demander un Rapport de Score",
        "msg_info": "Vous pouvez envoyer un message à l'administrateur pour demander la génération de votre rapport de score officiel.",
        "msg_form_group": "📝 Nouveau Message",
        "msg_sujet_lbl": "Sujet:",
        "msg_sujet_ph": "Ex: Demande de rapport de score",
        "msg_sujet_default": "Demande de génération de rapport de score",
        "msg_contenu_lbl": "Message:",
        "msg_contenu_ph": "Expliquez votre demande...",
        "msg_contenu_default": "Bonjour,\nJe souhaite obtenir mon rapport de score de crédit officiel. Pourriez-vous le générer?\nMerci.",
        "msg_send_btn": "📤  Envoyer la Demande",
        "msg_empty_error": "Le message ne peut pas être vide.",
        "msg_sent_ok": "✅ Votre demande a été envoyée à l'administrateur.\nVous serez informé(e) dès que le rapport est disponible.",
        "msg_hist_group": "📋 Mes Demandes Précédentes",
        "msg_hist_cols": ["Date", "Sujet", "Statut"],
        "msg_read": "✅ Lu",
        "msg_pending": "⏳ En attente",
        # Inbox
        "inbox_title": "📥 Messages de l'Administrateur",
        "inbox_info": "Retrouvez ici tous les messages que l'administrateur du système vous a envoyés.",
        "inbox_cols": ["Date", "De", "Sujet", "Statut"],
        "inbox_detail_group": "📝 Contenu du Message",
        "inbox_click_hint": "Cliquez sur un message pour le lire.",
        "inbox_new": "🔔 Nouveau",
        # Rapport PDF
        "rapport_title": "📄 Mon Rapport de Score Officiel",
        "rapport_no_report": "⏳ Aucun rapport signé disponible pour le moment.",
        "rapport_dl_btn": "⬇️  TÉLÉCHARGER MON RAPPORT PDF",
        "rapport_info": "ℹ️  Votre rapport est disponible dès que l'administrateur l'a généré et signé numériquement suite à votre demande.",
        "rapport_save_dlg": "Enregistrer le rapport PDF",
        "rapport_saved": "✅ Rapport enregistré avec succès !\n{}",
        "rapport_not_found": "Fichier introuvable sur le serveur.",
        # Partenaire
        "part_nav_rapports": "Rapports Disponibles",
        "part_nav_clients": "Mes Clients Emprunteurs",
        "part_nav_notifications": "Notifications",
        "part_rapports_title": "📄 Rapports de Score Disponibles",
        "part_rapports_info": "Rapports officiels générés par l'administrateur du système.",
        "part_rapports_search_ph": "🔍 Rechercher par ID rapport, nom ou code client...",
        "part_rapports_cols": ["ID", "Code Client", "Nom Client", "Score", "Catégorie", "Plafond (FCFA)", "Date", "Télécharger"],
        "part_rapports_count": "{} rapport(s) disponible(s)",
        "part_rapports_open_btn": "⬇️ Ouvrir",
        "part_rapports_unavailable": "Non disponible",
        "part_clients_title": "👥 Mes Clients Emprunteurs",
        "part_clients_add_btn": "➕ Ajouter Client Emprunteur",
        "part_clients_cols": ["Code", "Nom", "Téléphone", "Montant Prêt (FCFA)", "Date Prêt", "Score Actuel", "Statut Prêt"],
        "part_clients_hist_group": "📊 Historique du Client Sélectionné",
        "part_clients_hist_hint": "Cliquez sur un client pour voir son historique.",
        "part_clients_tab_avant": "📅 Avant Prêt",
        "part_clients_tab_apres": "📅 Après Prêt",
        "part_clients_tx_cols": ["Date", "Type", "Montant (FCFA)", "Solde Après", "Opérateur"],
        "part_notif_title": "🔔 Notifications de l'Administrateur",
        "part_notif_info": "L'administrateur vous notifie ici des comportements de vos clients.",
        "part_notif_cols": ["Date", "Client", "Type", "Titre", "Message", "Statut"],
        "part_notif_read": "✅ Lu",
        "part_notif_unread": "🔔 Non lu",
        "part_notif_count": "{} notification(s) non lue(s) sur {}",
        "part_notif_badge": "🔔 {} notification(s) non lue(s)",
        "part_logout": "🚪  Déconnexion",
        # Paramètres (textes codés en dur)
        "settings_tab_demo_label": "🎲 Démo",
        "settings_tab_users_label": "👥 Utilisateurs",
        "settings_tab_sec_label": "🔐 Sécurité",
        "settings_tab_audit_label": "📋 Audit",
        "settings_tab_theme_label": "🎨 Thème",
        "settings_tab_lang_label": "🌐 Langue / Language",
        # Navigation commerçant (en plus des clés "nav client" déjà définies)
        "nav_financement": "Financement Stock",
        # Inscription — Commerçant / Vendeur
        "register_role_commercant_title": "Commerçant / Vendeur",
        "register_role_commercant_desc": "Vous vendez des articles et cherchez un financement bancaire pour élargir votre stock, sur la base de l'historique de vos dépôts/retraits.",
        "register_commercant_page_title": "🛍️  Inscription — Commerçant / Vendeur",
        "register_commercant_group": "Informations sur votre commerce",
        "register_commercant_btn": "  ✅  CRÉER MON COMPTE COMMERÇANT",
        # Espace Commerçant
        "commercant_sidebar_title": "Espace Commerçant",
        "commercant_info_card_title": "🛍️ Mon Commerce",
        "commercant_info_secteur": "Secteur d'activité",
        "commercant_info_articles": "Type d'articles vendus",
        "commercant_info_stock": "Stock estimé",
        "commercant_info_objectif": "Objectif de financement",
        "commercant_info_no_profile": "Aucune fiche commerçant associée à votre compte.",
        # Page Financement (côté commerçant)
        "financement_title": "💰 Demande de Financement — Élargir Mes Articles",
        "financement_info": "Sur la base de l'historique de vos transactions (dépôts et retraits que vous effectuez régulièrement), demandez un financement auprès des banques et institutions partenaires pour élargir votre stock d'articles.",
        "financement_form_group": "📝 Nouvelle Demande de Financement",
        "financement_fournisseur_lbl": "Fournisseur à solliciter:",
        "financement_fournisseur_placeholder": "-- Choisir un fournisseur --",
        "financement_fournisseur_aucun": "Aucun fournisseur disponible pour le moment",
        "financement_fournisseur_required_error": "Veuillez choisir le fournisseur (banque/IMF) auquel adresser votre demande.",
        "financement_montant_lbl": "Montant souhaité (FCFA):",
        "financement_duree_lbl": "Durée souhaitée (mois):",
        "financement_articles_lbl": "Articles / stock à financer:",
        "financement_articles_ph": "Ex: Réapprovisionnement en riz, huile et savon pour la boutique",
        "financement_motif_lbl": "Motif de la demande:",
        "financement_motif_ph": "Expliquez pourquoi vous souhaitez élargir vos articles...",
        "financement_send_btn": "📤  Envoyer la Demande de Financement",
        "financement_score_hint": "💡 Un score de crédit à jour renforce votre dossier. Pensez à le calculer avant d'envoyer votre demande.",
        "financement_empty_error": "Veuillez indiquer un montant et décrire les articles à financer.",
        "financement_sent_ok": "✅ Votre demande de financement a été transmise aux partenaires (banques/IMF).\nVous serez informé(e) de leur décision.",
        "financement_hist_group": "📋 Historique de Mes Demandes",
        "financement_hist_cols": ["Date", "Fournisseur", "Montant (FCFA)", "Articles / Stock", "Statut", "Commentaire"],
        "financement_statut_attente": "⏳ En attente",
        "financement_statut_approuve": "✅ Approuvée",
        "financement_statut_rejete": "❌ Rejetée",
        # Espace Partenaire — Demandes de financement des commerçants
        "part_nav_financement": "Demandes Financement",
        "part_financement_title": "🛍️ Demandes de Financement — Commerçants",
        "part_financement_info": "Demandes de financement pour l'élargissement de stock d'articles, soumises par des commerçants sur la base de leur historique de transactions (dépôts/retraits).",
        "part_financement_cols": ["Date", "Commerçant", "Secteur", "Articles / Stock", "Montant (FCFA)", "Score", "Statut"],
        "part_financement_detail_group": "📋 Détail de la Demande Sélectionnée",
        "part_financement_click_hint": "Cliquez sur une demande pour voir le détail et décider.",
        "part_financement_approve_btn": "✅  Approuver",
        "part_financement_reject_btn": "❌  Rejeter",
        "part_financement_comment_ph": "Commentaire (optionnel)...",
        "part_financement_decision_ok": "✅ Décision enregistrée.",
        "part_financement_none_selected": "Sélectionnez d'abord une demande dans la liste.",
        "part_financement_already_decided": "Cette demande a déjà été traitée.",
    },
    "en": {
        # Login
        "login_title": "Login",
        "login_sub": "AI Credit Scoring — Multi-Role Platform",
        "login_btn_username": "👤  Username",
        "login_btn_email": "✉️  Email address",
        "login_group": "Identification",
        "login_user_lbl": "User:",
        "login_user_ph": "Username",
        "login_pwd": "Password:",
        "login_pwd_ph": "Password",
        "login_btn": "  🔐  SIGN IN",
        "login_empty": "Please fill in all fields.",
        "login_auth": "Authenticating...",
        "login_error": "❌ Incorrect credentials.",
        "login_locked": "🔒 Account locked until",
        # Navigation admin
        "nav_dashboard": "Dashboard",
        "nav_clients": "Clients",
        "nav_scoring": "AI Scoring",
        "nav_partenaires": "Partners",
        "nav_messages": "Messages",
        "nav_settings": "Settings",
        "nav_logout": "🚪  Logout",
        # Navigation client
        "nav_score": "My Score",
        "nav_transactions": "My Transactions",
        "nav_message": "Request Report",
        "nav_inbox": "Inbox",
        "nav_rapport": "My PDF Report",
        # Dashboard
        "dashboard_title": "📊 Dashboard",
        "stat_total_clients": "Total Clients",
        "stat_scores": "Scores Calculated",
        "stat_avg": "Average Score",
        "stat_partenaires": "Partners",
        "stat_credits": "Approved Credits",
        "stat_msgs": "Admin Messages",
        "stat_enregistres": "registered",
        "stat_evaluations": "evaluations",
        "stat_actifs": "active",
        "stat_dossiers": "files",
        "stat_non_lus": "unread",
        "recent_activity": "🕐 Recent Activity",
        # Settings
        "settings_title": "⚙️ Settings & Administration",
        "tab_demo": "🎲 Demo",
        "tab_users": "👥 Users",
        "tab_security": "🔐 Security",
        "tab_audit": "📋 Audit",
        "tab_theme": "🎨 Theme",
        "tab_language": "🌐 Language",
        "demo_group": "🎲 Demo Data",
        "demo_info": "Generate fictitious clients with simulated transactions.",
        "demo_nb": "Number of clients:",
        "demo_btn": "🚀  Generate Demo Data",
        "users_title": "👥 System User Management",
        "users_clients_tab": "👤 Clients",
        "users_part_tab": "🏦 Partners",
        "users_admin_tab": "👑 Administrators",
        "users_refresh": "🔄 Refresh all users",
        "users_cols": ["Username", "Full Name", "Email", "Role", "Status", "Last Login"],
        "security_group_title": "Change My Password",
        "security_who": "This form changes the password of YOUR administrator account",
        "security_old": "Old password:",
        "security_new": "New password:",
        "security_confirm": "Confirm:",
        "security_btn": "🔄 Update",
        "backup_group": "💾 Backup",
        "backup_btn": "💾  Create Backup",
        "audit_cols": ["Date/Time", "User", "Action", "Details"],
        "audit_refresh": "🔄 Refresh",
        "theme_group": "🎨 Interface Theme Selection",
        "theme_info": "Choose a visual theme to customize the appearance of the application.\nThe theme will be applied immediately.",
        "lang_group": "🌐 Choix de la Langue / Language Selection",
        "lang_info": "Choose the interface language. Content will be updated immediately.",
        "lang_fr_btn": "🇫🇷  Français",
        "lang_en_btn": "🇬🇧  English",
        "lang_applied": "✅ Language applied: English",
        "lang_applied_en": "✅ Langue appliquée : Français",
        "confirm_demo": "Create {} demo clients?",
        "demo_success": "✅ {} clients created!",
        # Client page buttons
        "clients_btn_simple": "➕ Simple Client",
        "clients_btn_with_account": "👤 Client with Account",
        "clients_btn_delete": "🗑️ Delete",
        "clients_delete_title": "Delete client",
        "clients_delete_msg": "Are you sure you want to delete {} ?\nAll their data (transactions, scores, messages) will be erased.\nThis action is irreversible.",
        "clients_delete_ok": "✅ Client {} deleted successfully.",
        "clients_no_selection": "Please select a client from the list first.",
        # Partner page buttons
        "partenaires_btn_add": "➕ New Partner",
        "partenaires_btn_delete": "🗑️ Delete Partner",
        "partenaires_delete_title": "Delete partner",
        "partenaires_delete_msg": "Are you sure you want to delete partner {} ?\nTheir access account will be removed.\nThis action is irreversible.",
        "partenaires_delete_ok": "✅ Partner {} deleted successfully.",
        "partenaires_no_selection": "Please select a partner from the list first.",
        # Loan repayment date (partner client section)
        "pret_date_remboursement": "Loan repayment date",
        "pret_client_label": "Selected client",
        "pret_aucun_client": "No client selected",
        "pret_save_date_btn": "💾 Save date",
        "pret_date_saved": "✅ Repayment date saved.",
        # Messages
        "msg_confirm_yes": "Delete",
        "msg_cancel": "Cancel",
        # System messages
        "msg_pwd_mismatch": "New passwords do not match.",
        "msg_pwd_short": "Minimum 8 characters.",
        "msg_pwd_wrong": "Old password incorrect.",
        "msg_pwd_ok": "✅ Password updated!",
        "msg_backup_ok": "✅ Backup created:\n{}",
        "theme_applied": "✅ Theme « {} » applied!\nRestart the application to save permanently.",
        # Scoring
        "scoring_select": "🔍 Select a Client",
        "score_title": "📊 My Credit Score",
        "score_calc_btn": "🧠  Calculate My Score",
        "score_calc_wait": "⏳ Calculating...",
        "score_card_plafond": "Credit Limit",
        "score_card_taux": "Monthly Rate",
        "score_card_cat": "Category",
        "score_reco_group": "💡 Recommendations to improve your score",
        "score_comp_group": "📈 Score component details",
        "score_comp_cols": ["Component", "Points obtained", "Weight"],
        "score_calc_sys": "Calculated by the system",
        "score_no_profile": "No client profile linked to your account.",
        # Transactions
        "tx_title": "💳 My Transaction History",
        "tx_no_profile": "No client profile linked.",
        "tx_cols": ["Date", "Type", "Amount (FCFA)", "Balance After", "Operator", "Reference"],
        "tx_count": "{} transaction(s) in your history",
        "tx_import_intro": "No Mobile Money history yet? Import a file of your merchant payments/withdrawals, or simulate fictitious transactions to get a first indicative score.",
        "tx_import_btn": "📂  Import CSV/Excel",
        "tx_template_btn": "📄  Download template",
        "tx_simulate_btn": "🎲  Simulate my transactions",
        "tx_calc_score_btn": "🧠  Calculate my score",
        "tx_import_dialog_title": "Import my transaction history",
        "tx_import_dialog_filter": "CSV/Excel files (*.csv *.xlsx *.xlsm *.xls);;All files (*)",
        "tx_import_error_title": "Import error",
        "tx_import_success_title": "Import complete",
        "tx_import_success_msg": "✅ {}/{} row(s) imported successfully.",
        "tx_import_errors_msg": "\n⚠️ {} row(s) had errors (see details).",
        "tx_import_errors_detail_title": "Import error details",
        "tx_template_saved_title": "Template saved",
        "tx_template_saved_msg": "The CSV template was saved here:\n{}\n\nFill it in with your merchant payment/withdrawal history, then import it.",
        "tx_simulate_dialog_title": "Simulate my transactions",
        "tx_simulate_dialog_intro": "Generate realistic but fictitious merchant payments and withdrawals over the chosen period, to get an indicative score while you wait for your real history.",
        "tx_simulate_nb_paiements": "Number of merchant payments received:",
        "tx_simulate_nb_retraits": "Number of merchant withdrawals:",
        "tx_simulate_period": "Over the last (days):",
        "tx_simulate_ok_btn": "🎲  Generate",
        "tx_simulate_success_title": "Simulation complete",
        "tx_simulate_success_msg": "✅ {} fictitious transaction(s) generated and added to your history.\n\nYou can now calculate your score.",
        "tx_after_action_hint": "Go to the \"My Score\" tab to calculate and get your score to attach to your financing report.",
        "tx_score_computing": "⏳ Computing...",
        # Client messages
        "msg_title": "✉️ Request a Score Report",
        "msg_info": "You can send a message to the administrator to request the generation of your official score report.",
        "msg_form_group": "📝 New Message",
        "msg_sujet_lbl": "Subject:",
        "msg_sujet_ph": "Ex: Score report request",
        "msg_sujet_default": "Request to generate score report",
        "msg_contenu_lbl": "Message:",
        "msg_contenu_ph": "Explain your request...",
        "msg_contenu_default": "Hello,\nI would like to obtain my official credit score report. Could you generate it?\nThank you.",
        "msg_send_btn": "📤  Send Request",
        "msg_empty_error": "The message cannot be empty.",
        "msg_sent_ok": "✅ Your request has been sent to the administrator.\nYou will be notified when the report is available.",
        "msg_hist_group": "📋 My Previous Requests",
        "msg_hist_cols": ["Date", "Subject", "Status"],
        "msg_read": "✅ Read",
        "msg_pending": "⏳ Pending",
        # Inbox
        "inbox_title": "📥 Administrator Messages",
        "inbox_info": "Find here all messages sent to you by the system administrator.",
        "inbox_cols": ["Date", "From", "Subject", "Status"],
        "inbox_detail_group": "📝 Message Content",
        "inbox_click_hint": "Click a message to read it.",
        "inbox_new": "🔔 New",
        # Rapport PDF
        "rapport_title": "📄 My Official Score Report",
        "rapport_no_report": "⏳ No signed report available at the moment.",
        "rapport_dl_btn": "⬇️  DOWNLOAD MY PDF REPORT",
        "rapport_info": "ℹ️  Your report is available once the administrator has generated and digitally signed it following your request.",
        "rapport_save_dlg": "Save PDF Report",
        "rapport_saved": "✅ Report saved successfully!\n{}",
        "rapport_not_found": "File not found on the server.",
        # Partner
        "part_nav_rapports": "Available Reports",
        "part_nav_clients": "My Borrowing Clients",
        "part_nav_notifications": "Notifications",
        "part_rapports_title": "📄 Available Score Reports",
        "part_rapports_info": "Official reports generated by the system administrator.",
        "part_rapports_search_ph": "🔍 Search by report ID, name or client code...",
        "part_rapports_cols": ["ID", "Client Code", "Client Name", "Score", "Category", "Limit (FCFA)", "Date", "Download"],
        "part_rapports_count": "{} report(s) available",
        "part_rapports_open_btn": "⬇️ Open",
        "part_rapports_unavailable": "Not available",
        "part_clients_title": "👥 My Borrowing Clients",
        "part_clients_add_btn": "➕ Add Borrowing Client",
        "part_clients_cols": ["Code", "Name", "Phone", "Loan Amount (FCFA)", "Loan Date", "Current Score", "Loan Status"],
        "part_clients_hist_group": "📊 Selected Client History",
        "part_clients_hist_hint": "Click a client to view their history.",
        "part_clients_tab_avant": "📅 Before Loan",
        "part_clients_tab_apres": "📅 After Loan",
        "part_clients_tx_cols": ["Date", "Type", "Amount (FCFA)", "Balance After", "Operator"],
        "part_notif_title": "🔔 Administrator Notifications",
        "part_notif_info": "The administrator notifies you here about your clients' behaviour.",
        "part_notif_cols": ["Date", "Client", "Type", "Title", "Message", "Status"],
        "part_notif_read": "✅ Read",
        "part_notif_unread": "🔔 Unread",
        "part_notif_count": "{} unread notification(s) out of {}",
        "part_notif_badge": "🔔 {} unread notification(s)",
        "part_logout": "🚪  Logout",
        # Settings (hard-coded labels)
        "settings_tab_demo_label": "🎲 Demo",
        "settings_tab_users_label": "👥 Users",
        "settings_tab_sec_label": "🔐 Security",
        "settings_tab_audit_label": "📋 Audit",
        "settings_tab_theme_label": "🎨 Theme",
        "settings_tab_lang_label": "🌐 Language",
        # Merchant navigation (in addition to existing "client nav" keys)
        "nav_financement": "Stock Financing",
        # Registration — Merchant / Seller
        "register_role_commercant_title": "Merchant / Seller",
        "register_role_commercant_desc": "You sell goods and are looking for bank financing to expand your stock, based on your deposit/withdrawal history.",
        "register_commercant_page_title": "🛍️  Registration — Merchant / Seller",
        "register_commercant_group": "Information about your business",
        "register_commercant_btn": "  ✅  CREATE MY MERCHANT ACCOUNT",
        # Merchant space
        "commercant_sidebar_title": "Merchant Space",
        "commercant_info_card_title": "🛍️ My Business",
        "commercant_info_secteur": "Business sector",
        "commercant_info_articles": "Type of goods sold",
        "commercant_info_stock": "Estimated stock",
        "commercant_info_objectif": "Financing objective",
        "commercant_info_no_profile": "No merchant profile linked to your account.",
        # Financing page (merchant side)
        "financement_title": "💰 Financing Request — Expand My Goods",
        "financement_info": "Based on your transaction history (deposits and withdrawals you make regularly), request financing from partner banks and institutions to expand your stock of goods.",
        "financement_form_group": "📝 New Financing Request",
        "financement_fournisseur_lbl": "Supplier to contact:",
        "financement_fournisseur_placeholder": "-- Choose a supplier --",
        "financement_fournisseur_aucun": "No supplier available at the moment",
        "financement_fournisseur_required_error": "Please choose the supplier (bank/MFI) to send your request to.",
        "financement_montant_lbl": "Amount requested (FCFA):",
        "financement_duree_lbl": "Desired duration (months):",
        "financement_articles_lbl": "Goods / stock to finance:",
        "financement_articles_ph": "E.g.: Restock rice, oil and soap for the shop",
        "financement_motif_lbl": "Reason for the request:",
        "financement_motif_ph": "Explain why you want to expand your goods...",
        "financement_send_btn": "📤  Send Financing Request",
        "financement_score_hint": "💡 An up-to-date credit score strengthens your file. Consider calculating it before sending your request.",
        "financement_empty_error": "Please provide an amount and describe the goods to finance.",
        "financement_sent_ok": "✅ Your financing request has been sent to partners (banks/MFIs).\nYou will be informed of their decision.",
        "financement_hist_group": "📋 My Request History",
        "financement_hist_cols": ["Date", "Supplier", "Amount (FCFA)", "Goods / Stock", "Status", "Comment"],
        "financement_statut_attente": "⏳ Pending",
        "financement_statut_approuve": "✅ Approved",
        "financement_statut_rejete": "❌ Rejected",
        # Partner space — Merchant financing requests
        "part_nav_financement": "Financing Requests",
        "part_financement_title": "🛍️ Financing Requests — Merchants",
        "part_financement_info": "Stock financing requests submitted by merchants based on their transaction history (deposits/withdrawals).",
        "part_financement_cols": ["Date", "Merchant", "Sector", "Goods / Stock", "Amount (FCFA)", "Score", "Status"],
        "part_financement_detail_group": "📋 Selected Request Detail",
        "part_financement_click_hint": "Click a request to see details and decide.",
        "part_financement_approve_btn": "✅  Approve",
        "part_financement_reject_btn": "❌  Reject",
        "part_financement_comment_ph": "Comment (optional)...",
        "part_financement_decision_ok": "✅ Decision saved.",
        "part_financement_none_selected": "Please select a request from the list first.",
        "part_financement_already_decided": "This request has already been processed.",
    }
}

# Langue courante (global)
CURRENT_LANG = "fr"


def t(key: str, *args) -> str:
    """Retourne la traduction de la clé pour la langue courante."""
    val = TRANSLATIONS.get(CURRENT_LANG, TRANSLATIONS["fr"]).get(key, key)
    if args:
        try:
            return val.format(*args)
        except Exception:
            return val
    return val


def set_language(lang: str):
    """Définit la langue globale."""
    global CURRENT_LANG
    CURRENT_LANG = lang


def build_sidebar_lang_switcher(owner) -> QWidget:
    """Construit un petit sélecteur de langue (FR / EN) destiné à la barre
    latérale des espaces Agent et Commerçant. `owner` doit exposer une
    méthode `_on_change_language(lang)`. Les boutons créés sont stockés sur
    `owner.btn_lang_fr` / `owner.btn_lang_en` pour pouvoir être resynchronisés
    depuis `_refresh_language()`."""
    wrap = QWidget()
    row = QHBoxLayout(wrap)
    row.setContentsMargins(0, 4, 0, 4)
    row.setSpacing(4)

    def _mk(label, lang):
        btn = QPushButton(label)
        btn.setCheckable(True)
        btn.setFixedHeight(26)
        btn.setStyleSheet(f"""
            QPushButton {{ background-color: {COLORS['bg_input']}; color: {COLORS['text_muted']};
                border: 1px solid {COLORS['border']}; border-radius: 5px; font-size: 8pt; font-weight: bold; }}
            QPushButton:checked {{ background-color: {COLORS['primary']}; color: white; border-color: {COLORS['primary']}; }}
        """)
        btn.setChecked(CURRENT_LANG == lang)
        btn.clicked.connect(lambda checked, l=lang: owner._on_change_language(l))
        return btn

    owner.btn_lang_fr = _mk("🇫🇷 FR", "fr")
    owner.btn_lang_en = _mk("🇬🇧 EN", "en")
    row.addWidget(owner.btn_lang_fr)
    row.addWidget(owner.btn_lang_en)
    return wrap


def sync_sidebar_lang_switcher(owner):
    """Resynchronise l'état coché des boutons FR/EN d'un sélecteur créé par
    `build_sidebar_lang_switcher`, si présent sur `owner`."""
    if hasattr(owner, 'btn_lang_fr') and hasattr(owner, 'btn_lang_en'):
        owner.btn_lang_fr.setChecked(CURRENT_LANG == "fr")
        owner.btn_lang_en.setChecked(CURRENT_LANG == "en")


def apply_language_globally(lang: str):
    """Change la langue de l'application et rafraîchit immédiatement le
    texte de toutes les fenêtres actuellement ouvertes (Admin, Agent,
    Commerçant, Fournisseur, ...). Point d'entrée unique utilisé par tous
    les sélecteurs de langue de l'application (onglet Paramètres,
    barre latérale Agent, barre latérale Commerçant, etc.) afin que le
    changement de langue soit toujours cohérent, où qu'il soit déclenché."""
    set_language(lang)
    app = QApplication.instance()
    if app:
        for widget in app.topLevelWidgets():
            if hasattr(widget, '_refresh_language'):
                widget._refresh_language()


# ─── Thread de Calcul ML ──────────────────────────────────────────────────────
class ScoreWorker(QThread):
    result_ready = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, client_id, user_id):
        super().__init__()
        self.client_id = client_id
        self.user_id = user_id

    def run(self):
        try:
            client = db.get_client_by_id(self.client_id)
            transactions = db.get_client_transactions(self.client_id, limit=500)
            features = ml.extract_features(transactions, client)
            result = ml.calculate_score(features, client)
            result["client"] = client
            score_id = db.save_score(
                self.client_id, result["score"], result["categorie"],
                result["plafond_credit"], result.get("taux_interet"),
                result, self.user_id
            )
            result["score_id"] = score_id
            self.result_ready.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class ModelTrainWorker(QThread):
    """Entraîne le modèle ML de scoring en arrière-plan (ne bloque pas l'UI)."""
    result_ready = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, n_clients: int):
        super().__init__()
        self.n_clients = n_clients

    def run(self):
        try:
            metadata = ml_model.train_model(n_clients=self.n_clients)
            self.result_ready.emit(metadata)
        except Exception as e:
            self.error.emit(str(e))


# ─── Fenêtre de Connexion ─────────────────────────────────────────────────────
class LoginWindow(QDialog):
    login_success = pyqtSignal(dict)

    def __init__(self, prefill_username: str = None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} - Connexion")
        self.setMinimumSize(380, 520)
        self.resize(440, 580)
        self.setModal(True)
        self._setup_ui()
        if prefill_username:
            self.txt_identifiant.setText(prefill_username)
            self.txt_password.setFocus()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 30, 40, 30)
        layout.setSpacing(15)

        lbl_logo = QLabel("💳")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 48pt;")
        layout.addWidget(lbl_logo)

        lbl_title = QLabel(APP_NAME)
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        lbl_sub = QLabel("Scoring Crédit IA — Plateforme Multi-Rôles")
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_sub)

        layout.addSpacing(5)

        # ── Boutons de basculement mode connexion ──
        mode_layout = QHBoxLayout()
        self.btn_mode_username = QPushButton("👤  Nom d'utilisateur")
        self.btn_mode_email    = QPushButton("✉️  Adresse e-mail")
        for btn in (self.btn_mode_username, self.btn_mode_email):
            btn.setCheckable(True)
            btn.setFixedHeight(32)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS['bg_input']};
                    color: {COLORS['text_muted']};
                    border: 1px solid {COLORS['border']};
                    border-radius: 6px;
                    font-size: 9pt;
                    padding: 0 10px;
                }}
                QPushButton:checked {{
                    background-color: {COLORS['primary']};
                    color: white;
                    font-weight: bold;
                    border: none;
                }}
            """)
        self.btn_mode_username.setChecked(True)
        self.btn_mode_username.clicked.connect(lambda: self._switch_mode("username"))
        self.btn_mode_email.clicked.connect(lambda: self._switch_mode("email"))
        mode_layout.addWidget(self.btn_mode_username)
        mode_layout.addWidget(self.btn_mode_email)
        layout.addLayout(mode_layout)

        # ── Formulaire ──
        grp = QGroupBox("Identification")
        self.form = QFormLayout(grp)
        self.form.setSpacing(12)

        self.lbl_identifiant = QLabel("Utilisateur:")
        self.txt_identifiant = QLineEdit()
        self.txt_identifiant.setPlaceholderText("Nom d'utilisateur")

        self.txt_password = QLineEdit()
        self.txt_password.setEchoMode(QLineEdit.Password)
        self.txt_password.setPlaceholderText("Mot de passe")
        self.txt_password.returnPressed.connect(self._do_login)

        self.form.addRow(self.lbl_identifiant, self.txt_identifiant)
        self.form.addRow("Mot de passe:", self.txt_password)
        layout.addWidget(grp)

        self.lbl_error = QLabel()
        self.lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
        self.lbl_error.setAlignment(Qt.AlignCenter)
        self.lbl_error.setWordWrap(True)
        layout.addWidget(self.lbl_error)

        btn_login = QPushButton("  🔐  SE CONNECTER")
        btn_login.setObjectName("btn_secondary")
        btn_login.setFixedHeight(42)
        btn_login.clicked.connect(self._do_login)
        layout.addWidget(btn_login)

        lbl_version = QLabel(f"v{APP_VERSION}")
        lbl_version.setAlignment(Qt.AlignCenter)
        lbl_version.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        layout.addWidget(lbl_version)

    def _switch_mode(self, mode: str):
        """Bascule entre connexion par username et par email."""
        self.btn_mode_username.setChecked(mode == "username")
        self.btn_mode_email.setChecked(mode == "email")
        self.txt_identifiant.clear()
        self.lbl_error.setText("")
        if mode == "email":
            self.lbl_identifiant.setText("E-mail:")
            self.txt_identifiant.setPlaceholderText("exemple@domaine.com")
        else:
            self.lbl_identifiant.setText("Utilisateur:")
            self.txt_identifiant.setPlaceholderText("Nom d'utilisateur")

    def _do_login(self):
        identifiant = self.txt_identifiant.text().strip()
        password = self.txt_password.text()
        if not identifiant or not password:
            self.lbl_error.setText("Veuillez remplir tous les champs.")
            return
        self.lbl_error.setText("Authentification en cours...")
        QApplication.processEvents()
        # authenticate_user accepte username OU email
        result = db.authenticate_user(identifiant, password)
        if result is None:
            self.lbl_error.setText("❌ Identifiants incorrects.")
        elif isinstance(result, dict) and result.get("error") == "locked":
            self.lbl_error.setText(f"🔒 Compte bloqué jusqu'à {result['until']}.")
        else:
            self.lbl_error.setText("")
            self.login_success.emit(result)
            self.accept()


# =============================================================================
# ══════════════════════  INSCRIPTION (NOUVEAU COMPTE)  ═══════════════════════
# =============================================================================

class RegisterWindow(QDialog):
    """Formulaire d'auto-inscription. Seuls deux profils peuvent s'inscrire
    librement : Agent commercial (revendeur de crédit Orange/MTN) ou
    Fournisseur/Partenaire (institution qui finance la conversion en crédit
    de vente). Les autres rôles (admin, analyste...) restent créés par un
    administrateur depuis l'application."""
    register_success = pyqtSignal(str, str)  # (role, username) — pour préremplir le login

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} - Créer un compte")
        self.setMinimumSize(440, 640)
        self.resize(500, 680)
        self.setModal(True)
        self._setup_ui()

    # ── Structure générale : un QStackedWidget à 3 pages ──
    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.stack = QStackedWidget()
        self.page_choice = self._build_choice_page()
        self.page_agent = self._build_agent_page()
        self.page_partenaire = self._build_partenaire_page()
        self.page_commercant = self._build_commercant_page()
        self.stack.addWidget(self.page_choice)      # index 0
        self.stack.addWidget(self.page_agent)        # index 1
        self.stack.addWidget(self.page_partenaire)   # index 2
        self.stack.addWidget(self.page_commercant)   # index 3
        outer.addWidget(self.stack)

    # ── Page 0 : choix du profil ──
    def _build_choice_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 30, 40, 30)
        layout.setSpacing(14)

        lbl_logo = QLabel("📝")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 40pt;")
        layout.addWidget(lbl_logo)

        lbl_title = QLabel("Créer un compte")
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        lbl_sub = QLabel("Choisissez le type de compte que vous souhaitez créer")
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setWordWrap(True)
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_sub)

        layout.addSpacing(15)

        btn_agent = self._build_role_card(
            "🧑‍💼", "Agent commercial",
            "Vous revendez du crédit Mobile Money (MTN/Orange) et gérez votre stock.")
        btn_agent.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_agent))
        layout.addWidget(btn_agent)

        btn_partenaire = self._build_role_card(
            "🏦", "Fournisseur",
            "Fournisseur de crédit électronique aux agents commerciaux, ou institution "
            "finançant des commerçants qui étendent leurs ventes.")
        btn_partenaire.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_partenaire))
        layout.addWidget(btn_partenaire)

        btn_commercant = self._build_role_card(
            "🛍️", t("register_role_commercant_title"),
            t("register_role_commercant_desc"))
        btn_commercant.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_commercant))
        layout.addWidget(btn_commercant)

        layout.addStretch(1)

        btn_back = QPushButton("← Retour")
        btn_back.setFlat(True)
        btn_back.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        btn_back.clicked.connect(self.reject)
        layout.addWidget(btn_back, alignment=Qt.AlignCenter)
        return page

    def _build_role_card(self, icon: str, title: str, desc: str) -> QPushButton:
        btn = QPushButton()
        btn.setFixedHeight(78)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['bg_input']};
                border: 1px solid {COLORS['border']};
                border-radius: 8px;
                text-align: left;
                padding: 10px 14px;
            }}
            QPushButton:hover {{
                border-color: {COLORS['secondary']};
                background-color: {COLORS['bg_card']};
            }}
        """)
        inner = QHBoxLayout(btn)
        inner.setContentsMargins(6, 4, 6, 4)
        lbl_icon = QLabel(icon)
        lbl_icon.setStyleSheet("font-size: 26pt;")
        inner.addWidget(lbl_icon)
        text_col = QVBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"font-weight: bold; font-size: 11pt; color: {COLORS['text_light']}; border: none;")
        lbl_d = QLabel(desc)
        lbl_d.setWordWrap(True)
        lbl_d.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt; border: none;")
        text_col.addWidget(lbl_t)
        text_col.addWidget(lbl_d)
        inner.addLayout(text_col, stretch=1)
        return btn

    # ── Page 1 : inscription Agent commercial ──
    def _build_agent_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(35, 25, 35, 25)
        layout.setSpacing(10)

        lbl_title = QLabel("🧑‍💼  Inscription — Agent commercial")
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setStyleSheet(f"font-size: 12pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        grp = QGroupBox("Vos informations")
        form = QFormLayout(grp)
        form.setSpacing(8)

        self.ag_full_name = QLineEdit()
        self.ag_full_name.setPlaceholderText("Prénom Nom")
        form.addRow("Nom complet:", self.ag_full_name)

        self.ag_email = QLineEdit()
        self.ag_email.setPlaceholderText("exemple@domaine.com (optionnel)")
        form.addRow("E-mail:", self.ag_email)

        self.ag_operateur = QComboBox()
        self.ag_operateur.addItems(OPERATORS)
        form.addRow("Opérateur revendu:", self.ag_operateur)

        self.ag_numero_commercial = QLineEdit()
        self.ag_numero_commercial.setPlaceholderText("Numéro communiqué à vos clients (optionnel)")
        form.addRow("N° commercial:", self.ag_numero_commercial)

        # Découpage administratif de rattachement de l'agent, en cascade
        # cohérente : Région (10) → Département (58, filtré selon la région
        # choisie) → Arrondissement (filtré selon le département choisi).
        # Permet à un fournisseur d'agents commerciaux, lui-même rattaché à
        # un département par l'administrateur, de ne voir et contacter que
        # les agents de son département.
        self.ag_region = QComboBox()
        self.ag_region.addItem("— Choisir une région —", None)
        for region in REGIONS_CAMEROUN:
            self.ag_region.addItem(region, region)
        form.addRow("Région:", self.ag_region)

        self.ag_departement = QComboBox()
        self.ag_departement.addItem("— Choisir d'abord une région —", None)
        self.ag_departement.setEnabled(False)
        form.addRow("Département:", self.ag_departement)

        self.ag_arrondissement = QComboBox()
        self.ag_arrondissement.addItem("— Choisir d'abord un département —", None)
        self.ag_arrondissement.setEnabled(False)
        self.ag_arrondissement.setEditable(True)
        form.addRow("Arrondissement:", self.ag_arrondissement)

        self.ag_region.currentIndexChanged.connect(self._on_ag_region_changed)
        self.ag_departement.currentIndexChanged.connect(self._on_ag_departement_changed)

        self.ag_ville = QLineEdit()
        self.ag_ville.setPlaceholderText("Ex: Maroua")
        form.addRow("Ville:", self.ag_ville)

        self.ag_quartier = QLineEdit()
        self.ag_quartier.setPlaceholderText("Ex: Domayo (optionnel)")
        form.addRow("Quartier:", self.ag_quartier)

        self.ag_username = QLineEdit()
        self.ag_username.setPlaceholderText("Nom d'utilisateur")
        form.addRow("Utilisateur:", self.ag_username)

        self.ag_password = QLineEdit()
        self.ag_password.setEchoMode(QLineEdit.Password)
        self.ag_password.setPlaceholderText("Min. 8 caractères")
        form.addRow("Mot de passe:", self.ag_password)

        self.ag_password_confirm = QLineEdit()
        self.ag_password_confirm.setEchoMode(QLineEdit.Password)
        self.ag_password_confirm.setPlaceholderText("Confirmer le mot de passe")
        self.ag_password_confirm.returnPressed.connect(self._do_register_agent)
        form.addRow("Confirmation:", self.ag_password_confirm)

        layout.addWidget(grp)

        grp_consent = QGroupBox("Suivi automatique de votre stock")
        consent_layout = QVBoxLayout(grp_consent)
        self.ag_chk_autorisation_messages = QCheckBox(
            "J'autorise l'application à accéder à mes messages de transactions "
            "(SMS Mobile Money) pour suivre automatiquement mon approvisionnement "
            "et mes ventes, et me montrer chaque semaine ce qu'il me reste à écouler "
            "pour atteindre mon objectif.")
        self.ag_chk_autorisation_messages.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 9pt;")
        consent_layout.addWidget(self.ag_chk_autorisation_messages)
        lbl_consent_note = QLabel("Optionnel — vous pourrez l'activer ou la désactiver à tout moment depuis votre espace.")
        lbl_consent_note.setWordWrap(True)
        lbl_consent_note.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        consent_layout.addWidget(lbl_consent_note)
        layout.addWidget(grp_consent)

        self.ag_lbl_error = QLabel()
        self.ag_lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
        self.ag_lbl_error.setAlignment(Qt.AlignCenter)
        self.ag_lbl_error.setWordWrap(True)
        layout.addWidget(self.ag_lbl_error)

        btn_register = QPushButton("  ✅  CRÉER MON COMPTE AGENT")
        btn_register.setObjectName("btn_secondary")
        btn_register.setFixedHeight(42)
        btn_register.clicked.connect(self._do_register_agent)
        layout.addWidget(btn_register)

        btn_back = QPushButton("← Choisir un autre profil")
        btn_back.setFlat(True)
        btn_back.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        btn_back.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_choice))
        layout.addWidget(btn_back, alignment=Qt.AlignCenter)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _on_ag_region_changed(self):
        """Recharge le sélecteur de département avec uniquement les
        départements de la région choisie, et réinitialise l'arrondissement
        (dépendant du département) pour garder la cascade cohérente."""
        region = self.ag_region.currentData()
        self.ag_departement.blockSignals(True)
        self.ag_departement.clear()
        if region:
            self.ag_departement.addItem("— Choisir un département —", None)
            for dep in DEPARTEMENTS_CAMEROUN_PAR_REGION.get(region, []):
                self.ag_departement.addItem(dep, dep)
            self.ag_departement.setEnabled(True)
        else:
            self.ag_departement.addItem("— Choisir d'abord une région —", None)
            self.ag_departement.setEnabled(False)
        self.ag_departement.blockSignals(False)
        self._on_ag_departement_changed()

    def _on_ag_departement_changed(self):
        """Recharge le sélecteur d'arrondissement avec uniquement les
        arrondissements du département choisi. Le champ reste éditable :
        si l'arrondissement exact de l'agent n'est pas dans la liste
        (couverture non exhaustive des 360 arrondissements du Cameroun),
        il peut être saisi librement plutôt que d'en choisir un incorrect."""
        departement = self.ag_departement.currentData()
        self.ag_arrondissement.clear()
        if departement:
            arrondissements = ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT.get(departement, [])
            self.ag_arrondissement.addItem("— Choisir un arrondissement —", None)
            for arr in arrondissements:
                self.ag_arrondissement.addItem(arr, arr)
            self.ag_arrondissement.setEnabled(True)
            self.ag_arrondissement.setEditText("")
        else:
            self.ag_arrondissement.addItem("— Choisir d'abord un département —", None)
            self.ag_arrondissement.setEnabled(False)

    def _do_register_agent(self):
        full_name = self.ag_full_name.text().strip()
        email = self.ag_email.text().strip()
        operateur = self.ag_operateur.currentText()
        numero_commercial = self.ag_numero_commercial.text().strip()
        ville = self.ag_ville.text().strip()
        quartier = self.ag_quartier.text().strip()
        region = self.ag_region.currentData()
        departement = self.ag_departement.currentData()
        arrondissement = self.ag_arrondissement.currentText().strip()
        if arrondissement.startswith("— "):
            arrondissement = ""
        username = self.ag_username.text().strip()
        password = self.ag_password.text()
        password_confirm = self.ag_password_confirm.text()

        if not full_name or not ville or not username or not password:
            self.ag_lbl_error.setText("Veuillez remplir tous les champs obligatoires.")
            return
        if password != password_confirm:
            self.ag_lbl_error.setText("Les mots de passe ne correspondent pas.")
            return

        self.ag_lbl_error.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        self.ag_lbl_error.setText("Création du compte en cours...")
        QApplication.processEvents()

        result = db.register_agent(
            username=username, password=password, full_name=full_name,
            operateur=operateur, ville=ville, quartier=quartier or None,
            email=email or None, numero_commercial=numero_commercial or None,
            autorisation_acces_messages=self.ag_chk_autorisation_messages.isChecked())

        if result.get("success"):
            # Démarre le premier cycle de stock (0 par défaut, l'admin réapprovisionnera).
            try:
                sdb.creer_ou_maj_agent_stock(
                    user_id=result["user_id"], operateur=result["operateur"],
                    ville=result["ville"], quartier=result["quartier"],
                    stock_initial=0, numero_commercial=result.get("numero_commercial"),
                    departement=departement, region=region,
                    arrondissement=arrondissement or None)
            except Exception as e:
                logging.getLogger(__name__).warning(f"Init stock agent échouée: {e}")
            self.register_success.emit("agent", username)
            self.accept()
        else:
            self.ag_lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
            self.ag_lbl_error.setText(f"❌ {result.get('error', 'Inscription impossible.')}")

    # ── Page 2 : inscription Fournisseur / Partenaire ──
    def _build_partenaire_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(35, 25, 35, 25)
        layout.setSpacing(10)

        lbl_title = QLabel("🏦  Inscription — Fournisseur")
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setStyleSheet(f"font-size: 12pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        # ── Choix du profil de fournisseur ──
        grp_type = QGroupBox("Quel type de fournisseur êtes-vous ?")
        type_layout = QVBoxLayout(grp_type)
        type_layout.setSpacing(6)

        self.pa_rb_agents = QRadioButton(
            "Fournisseur d'agents commerciaux — je fournis le crédit électronique "
            "(Mobile Money) que les agents commerciaux revendent à leurs clients.")
        self.pa_rb_commercants = QRadioButton(
            "Fournisseur de commerçants — je finance des commerçants (vendeurs "
            "d'articles : vêtements, etc.) qui souhaitent étendre leurs ventes.")
        for rb in (self.pa_rb_agents, self.pa_rb_commercants):
            rb.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 9pt;")
        self.pa_rb_commercants.setChecked(True)

        self.pa_type_group = QButtonGroup(self)
        self.pa_type_group.addButton(self.pa_rb_agents)
        self.pa_type_group.addButton(self.pa_rb_commercants)

        type_layout.addWidget(self.pa_rb_agents)
        type_layout.addWidget(self.pa_rb_commercants)
        layout.addWidget(grp_type)

        grp = QGroupBox("Informations de l'institution")
        form = QFormLayout(grp)
        form.setSpacing(8)

        self.pa_nom_institution = QLineEdit()
        self.pa_nom_institution.setPlaceholderText("Nom de l'institution / entreprise")
        form.addRow("Institution:", self.pa_nom_institution)

        self.pa_type_institution = QComboBox()
        self.pa_type_institution.addItems(["banque", "microfinance", "IMF", "coopérative"])
        self.pa_row_type_institution = form.rowCount() - 1
        form.addRow("Type:", self.pa_type_institution)

        # Uniquement pour un fournisseur d'agents commerciaux : quel(s)
        # réseau(x) Mobile Money il approvisionne.
        self.pa_operateur_fournis = QComboBox()
        self.pa_operateur_fournis.addItems(OPERATORS + ["Les deux"])
        self.pa_lbl_operateur_fournis = QLabel("Réseau fourni:")
        form.addRow(self.pa_lbl_operateur_fournis, self.pa_operateur_fournis)
        self.pa_lbl_operateur_fournis.setVisible(False)
        self.pa_operateur_fournis.setVisible(False)

        # Uniquement pour un fournisseur d'agents commerciaux : la région
        # puis le département (parmi les 58 du Cameroun), en cascade
        # cohérente, qui subdivisent géographiquement les fournisseurs
        # d'agents entre eux. Seul le département est persisté (c'est le
        # niveau utilisé pour rattacher agents ↔ fournisseur) ; la région
        # n'est qu'une aide de sélection qui filtre la liste des départements.
        self.pa_region = QComboBox()
        self.pa_region.addItem("— Choisir une région —", None)
        for region in REGIONS_CAMEROUN:
            self.pa_region.addItem(region, region)
        self.pa_lbl_region = QLabel("Région *:")
        form.addRow(self.pa_lbl_region, self.pa_region)
        self.pa_lbl_region.setVisible(False)
        self.pa_region.setVisible(False)

        self.pa_departement = QComboBox()
        self.pa_departement.addItem("— Choisir d'abord une région —", None)
        self.pa_departement.setEnabled(False)
        self.pa_lbl_departement = QLabel("Département *:")
        form.addRow(self.pa_lbl_departement, self.pa_departement)
        self.pa_lbl_departement.setVisible(False)
        self.pa_departement.setVisible(False)

        def _on_pa_region_changed():
            region = self.pa_region.currentData()
            self.pa_departement.blockSignals(True)
            self.pa_departement.clear()
            if region:
                self.pa_departement.addItem("— Choisir un département —", None)
                for dep in DEPARTEMENTS_CAMEROUN_PAR_REGION.get(region, []):
                    self.pa_departement.addItem(dep, dep)
                self.pa_departement.setEnabled(True)
            else:
                self.pa_departement.addItem("— Choisir d'abord une région —", None)
                self.pa_departement.setEnabled(False)
            self.pa_departement.blockSignals(False)

        self.pa_region.currentIndexChanged.connect(_on_pa_region_changed)

        def _on_type_changed():
            is_agents = self.pa_rb_agents.isChecked()
            self.pa_lbl_operateur_fournis.setVisible(is_agents)
            self.pa_operateur_fournis.setVisible(is_agents)
            self.pa_lbl_region.setVisible(is_agents)
            self.pa_region.setVisible(is_agents)
            self.pa_lbl_departement.setVisible(is_agents)
            self.pa_departement.setVisible(is_agents)
            self.pa_type_institution.setVisible(not is_agents)
            form.labelForField(self.pa_type_institution).setVisible(not is_agents)

        self.pa_rb_agents.toggled.connect(_on_type_changed)
        self.pa_rb_commercants.toggled.connect(_on_type_changed)

        self.pa_contact_principal = QLineEdit()
        self.pa_contact_principal.setPlaceholderText("Nom du contact principal (optionnel)")
        form.addRow("Contact:", self.pa_contact_principal)

        self.pa_adresse = QLineEdit()
        self.pa_adresse.setPlaceholderText("Adresse (optionnel)")
        form.addRow("Adresse:", self.pa_adresse)

        self.pa_email = QLineEdit()
        self.pa_email.setPlaceholderText("exemple@domaine.com (optionnel)")
        form.addRow("E-mail:", self.pa_email)

        self.pa_username = QLineEdit()
        self.pa_username.setPlaceholderText("Nom d'utilisateur")
        form.addRow("Utilisateur:", self.pa_username)

        self.pa_password = QLineEdit()
        self.pa_password.setEchoMode(QLineEdit.Password)
        self.pa_password.setPlaceholderText("Min. 8 caractères")
        form.addRow("Mot de passe:", self.pa_password)

        self.pa_password_confirm = QLineEdit()
        self.pa_password_confirm.setEchoMode(QLineEdit.Password)
        self.pa_password_confirm.setPlaceholderText("Confirmer le mot de passe")
        self.pa_password_confirm.returnPressed.connect(self._do_register_partenaire)
        form.addRow("Confirmation:", self.pa_password_confirm)

        layout.addWidget(grp)

        self.pa_lbl_error = QLabel()
        self.pa_lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
        self.pa_lbl_error.setAlignment(Qt.AlignCenter)
        self.pa_lbl_error.setWordWrap(True)
        layout.addWidget(self.pa_lbl_error)

        btn_register = QPushButton("  ✅  CRÉER MON COMPTE PARTENAIRE")
        btn_register.setObjectName("btn_secondary")
        btn_register.setFixedHeight(42)
        btn_register.clicked.connect(self._do_register_partenaire)
        layout.addWidget(btn_register)

        btn_back = QPushButton("← Choisir un autre profil")
        btn_back.setFlat(True)
        btn_back.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        btn_back.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_choice))
        layout.addWidget(btn_back, alignment=Qt.AlignCenter)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _do_register_partenaire(self):
        nom_institution = self.pa_nom_institution.text().strip()
        type_institution = self.pa_type_institution.currentText()
        contact_principal = self.pa_contact_principal.text().strip()
        adresse = self.pa_adresse.text().strip()
        email = self.pa_email.text().strip()
        username = self.pa_username.text().strip()
        password = self.pa_password.text()
        password_confirm = self.pa_password_confirm.text()
        type_fournisseur = "agents" if self.pa_rb_agents.isChecked() else "commercants"
        operateur_fournis = self.pa_operateur_fournis.currentText() if type_fournisseur == "agents" else None
        departement = self.pa_departement.currentData() if type_fournisseur == "agents" else None

        if not nom_institution or not username or not password:
            self.pa_lbl_error.setText("Veuillez remplir tous les champs obligatoires.")
            return
        if password != password_confirm:
            self.pa_lbl_error.setText("Les mots de passe ne correspondent pas.")
            return
        if type_fournisseur == "agents" and not departement:
            self.pa_lbl_error.setText("Veuillez choisir votre département.")
            return

        self.pa_lbl_error.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        self.pa_lbl_error.setText("Création du compte en cours...")
        QApplication.processEvents()

        result = db.register_partenaire(
            username=username, password=password, nom_institution=nom_institution,
            contact_principal=contact_principal or None, type_institution=type_institution,
            adresse=adresse or None, email=email or None,
            type_fournisseur=type_fournisseur, operateur_fournis=operateur_fournis,
            departement=departement)

        if result.get("success"):
            self.register_success.emit("partenaire", username)
            self.accept()
        else:
            self.pa_lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
            self.pa_lbl_error.setText(f"❌ {result.get('error', 'Inscription impossible.')}")

    # ── Page 3 : inscription Commerçant / Vendeur ──
    def _build_commercant_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(35, 25, 35, 25)
        layout.setSpacing(10)

        lbl_title = QLabel(t("register_commercant_page_title"))
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setStyleSheet(f"font-size: 12pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        lbl_sub = QLabel(t("register_role_commercant_desc"))
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setWordWrap(True)
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        layout.addWidget(lbl_sub)

        # ── Photo de profil (optionnelle) ──
        # Le commerçant peut choisir une photo lors de la création de son
        # compte ; elle est copiée dans PHOTOS_DIR sous un nom unique et le
        # chemin est enregistré avec sa fiche commerçant (et sa fiche
        # client, pour affichage dans le reste de l'application).
        self.co_photo_path = None  # chemin final (copié) de la photo choisie
        photo_box = QVBoxLayout()
        photo_box.setSpacing(6)

        self.co_photo_preview = QLabel()
        self.co_photo_preview.setFixedSize(96, 96)
        self.co_photo_preview.setAlignment(Qt.AlignCenter)
        self.co_photo_preview.setStyleSheet(
            f"border: 2px dashed {COLORS['text_muted']}; border-radius: 48px; "
            f"color: {COLORS['text_muted']}; font-size: 22pt; background: transparent;")
        self.co_photo_preview.setText("👤")
        photo_row = QHBoxLayout()
        photo_row.addStretch()
        photo_row.addWidget(self.co_photo_preview)
        photo_row.addStretch()
        photo_box.addLayout(photo_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_choose_photo = QPushButton("  📷  Choisir une photo de profil")
        btn_choose_photo.setFlat(True)
        btn_choose_photo.setStyleSheet(f"color: {COLORS['secondary']}; font-size: 8pt;")
        btn_choose_photo.clicked.connect(self._pick_co_photo)
        btn_row.addWidget(btn_choose_photo)
        self.co_btn_remove_photo = QPushButton("  ✖  Retirer")
        self.co_btn_remove_photo.setFlat(True)
        self.co_btn_remove_photo.setStyleSheet(f"color: {COLORS['danger']}; font-size: 8pt;")
        self.co_btn_remove_photo.setVisible(False)
        self.co_btn_remove_photo.clicked.connect(self._remove_co_photo)
        btn_row.addWidget(self.co_btn_remove_photo)
        btn_row.addStretch()
        photo_box.addLayout(btn_row)

        lbl_photo_note = QLabel("Optionnel — vous pourrez l'ajouter ou la modifier plus tard.")
        lbl_photo_note.setAlignment(Qt.AlignCenter)
        lbl_photo_note.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 7.5pt;")
        photo_box.addWidget(lbl_photo_note)

        layout.addLayout(photo_box)

        grp = QGroupBox(t("register_commercant_group"))
        form = QFormLayout(grp)
        form.setSpacing(8)

        self.co_full_name = QLineEdit()
        self.co_full_name.setPlaceholderText("Prénom Nom")
        form.addRow("Nom complet:", self.co_full_name)

        self.co_nom_commerce = QLineEdit()
        self.co_nom_commerce.setPlaceholderText("Ex: Boutique Alimentation Générale Bello")
        form.addRow("Nom du commerce:", self.co_nom_commerce)

        self.co_secteur = QComboBox()
        self.co_secteur.setEditable(True)
        self.co_secteur.addItems([
            "Alimentation générale", "Vêtements & textiles", "Électronique",
            "Quincaillerie", "Cosmétiques", "Pièces détachées", "Autre"])
        form.addRow("Secteur d'activité:", self.co_secteur)

        self.co_type_articles = QLineEdit()
        self.co_type_articles.setPlaceholderText("Ex: Riz, huile, savon, boissons...")
        form.addRow("Articles vendus:", self.co_type_articles)

        self.co_telephone = QLineEdit()
        self.co_telephone.setPlaceholderText("Numéro Mobile Money utilisé pour vos dépôts/retraits")
        form.addRow("Téléphone:", self.co_telephone)

        self.co_numero_marchand = QLineEdit()
        self.co_numero_marchand.setPlaceholderText("Numéro marchand / code boutique (optionnel)")
        form.addRow("N° marchand:", self.co_numero_marchand)

        # Découpage administratif du commerçant, en cascade cohérente :
        # Région (10) → Département (58, filtré selon la région choisie) →
        # Arrondissement (filtré selon le département choisi). Permet de
        # rattacher géographiquement le commerçant, comme pour les agents.
        self.co_region = QComboBox()
        self.co_region.addItem("— Choisir une région —", None)
        for region in REGIONS_CAMEROUN:
            self.co_region.addItem(region, region)
        form.addRow("Région:", self.co_region)

        self.co_departement = QComboBox()
        self.co_departement.addItem("— Choisir d'abord une région —", None)
        self.co_departement.setEnabled(False)
        form.addRow("Département:", self.co_departement)

        self.co_arrondissement = QComboBox()
        self.co_arrondissement.addItem("— Choisir d'abord un département —", None)
        self.co_arrondissement.setEnabled(False)
        self.co_arrondissement.setEditable(True)
        form.addRow("Arrondissement:", self.co_arrondissement)

        self.co_region.currentIndexChanged.connect(self._on_co_region_changed)
        self.co_departement.currentIndexChanged.connect(self._on_co_departement_changed)

        # Ville et Quartier sont placés après le découpage administratif
        # (Région → Département → Arrondissement) pour suivre un ordre
        # du plus général (région) au plus précis (quartier).
        self.co_ville = QLineEdit()
        self.co_ville.setPlaceholderText("Ex: Maroua")
        form.addRow("Ville:", self.co_ville)

        self.co_quartier = QLineEdit()
        self.co_quartier.setPlaceholderText("Ex: Domayo (optionnel)")
        form.addRow("Quartier:", self.co_quartier)

        layout.addWidget(grp)

        # ── Pièces d'identité (CNI du commerçant + de ses témoins) ──
        # Chaque photo téléversée est immédiatement analysée par
        # l'algorithme de vision par ordinateur (id_vision.py) : résolution,
        # netteté, luminosité, et présence d'un visage pour le recto. Un
        # avertissement s'affiche tout de suite si la photo est inexploitable,
        # pour éviter de découvrir le problème plus tard lors de l'étude du
        # dossier de financement.
        grp_id = QGroupBox("Pièces d'identité (vérifiées automatiquement)")
        form_id = QFormLayout(grp_id)
        form_id.setSpacing(8)

        libelle_temoins = ("celle de votre témoin" if NB_TEMOINS_REQUIS == 1
                            else f"celle de {NB_TEMOINS_REQUIS} témoins/garants")
        lbl_id_note = QLabel(
            f"Chargez votre CNI (recto/verso) ainsi que {libelle_temoins}. "
            "Chaque photo est vérifiée automatiquement à la réception.")
        lbl_id_note.setWordWrap(True)
        lbl_id_note.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 7.5pt;")
        form_id.addRow(lbl_id_note)

        # Stocke, pour chaque pièce ("commercant_recto", "temoin1_verso"...),
        # le chemin du fichier copié sur le disque une fois validé.
        self.co_pieces_identite = {}

        form_id.addRow(self._build_piece_identite_row(
            "commercant_recto", "CNI recto (vous):", attendre_visage=True))
        form_id.addRow(self._build_piece_identite_row(
            "commercant_verso", "CNI verso (vous):", attendre_visage=False))

        self.co_temoin_noms = {}
        for i in range(1, NB_TEMOINS_REQUIS + 1):
            # Numérotation affichée uniquement si plusieurs témoins sont
            # exigés (NB_TEMOINS_REQUIS > 1) ; un seul témoin aujourd'hui.
            suffixe = "" if NB_TEMOINS_REQUIS == 1 else f" {i}"
            nom_temoin = QLineEdit()
            nom_temoin.setPlaceholderText(f"Nom complet du témoin{suffixe}")
            self.co_temoin_noms[i] = nom_temoin
            form_id.addRow(f"Nom témoin{suffixe}:", nom_temoin)
            form_id.addRow(self._build_piece_identite_row(
                f"temoin{i}_recto", f"CNI recto (témoin{suffixe}):", attendre_visage=True))
            form_id.addRow(self._build_piece_identite_row(
                f"temoin{i}_verso", f"CNI verso (témoin{suffixe}):", attendre_visage=False))

        layout.addWidget(grp_id)

        grp = QGroupBox()
        grp.setStyleSheet("QGroupBox { border: none; }")
        form = QFormLayout(grp)
        form.setSpacing(8)

        self.co_objectif = QTextEdit()
        self.co_objectif.setPlaceholderText(
            "Décrivez brièvement pourquoi vous cherchez un financement "
            "(ex: élargir le stock d'articles avant la rentrée scolaire)")
        self.co_objectif.setMaximumHeight(70)
        form.addRow("Objectif financement:", self.co_objectif)

        self.co_email = QLineEdit()
        self.co_email.setPlaceholderText("exemple@domaine.com (optionnel)")
        form.addRow("E-mail:", self.co_email)

        self.co_username = QLineEdit()
        self.co_username.setPlaceholderText("Nom d'utilisateur")
        form.addRow("Utilisateur:", self.co_username)

        self.co_password = QLineEdit()
        self.co_password.setEchoMode(QLineEdit.Password)
        self.co_password.setPlaceholderText("Min. 8 caractères")
        form.addRow("Mot de passe:", self.co_password)

        self.co_password_confirm = QLineEdit()
        self.co_password_confirm.setEchoMode(QLineEdit.Password)
        self.co_password_confirm.setPlaceholderText("Confirmer le mot de passe")
        self.co_password_confirm.returnPressed.connect(self._do_register_commercant)
        form.addRow("Confirmation:", self.co_password_confirm)

        layout.addWidget(grp)

        self.co_lbl_error = QLabel()
        self.co_lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
        self.co_lbl_error.setAlignment(Qt.AlignCenter)
        self.co_lbl_error.setWordWrap(True)
        layout.addWidget(self.co_lbl_error)

        btn_register = QPushButton(t("register_commercant_btn"))
        btn_register.setObjectName("btn_secondary")
        btn_register.setFixedHeight(42)
        btn_register.clicked.connect(self._do_register_commercant)
        layout.addWidget(btn_register)

        btn_back = QPushButton("← Choisir un autre profil")
        btn_back.setFlat(True)
        btn_back.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        btn_back.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_choice))
        layout.addWidget(btn_back, alignment=Qt.AlignCenter)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _on_co_region_changed(self):
        """Recharge le sélecteur de département avec uniquement les
        départements de la région choisie, et réinitialise l'arrondissement
        (dépendant du département) pour garder la cascade cohérente."""
        region = self.co_region.currentData()
        self.co_departement.blockSignals(True)
        self.co_departement.clear()
        if region:
            self.co_departement.addItem("— Choisir un département —", None)
            for dep in DEPARTEMENTS_CAMEROUN_PAR_REGION.get(region, []):
                self.co_departement.addItem(dep, dep)
            self.co_departement.setEnabled(True)
        else:
            self.co_departement.addItem("— Choisir d'abord une région —", None)
            self.co_departement.setEnabled(False)
        self.co_departement.blockSignals(False)
        self._on_co_departement_changed()

    def _on_co_departement_changed(self):
        """Recharge le sélecteur d'arrondissement avec uniquement les
        arrondissements du département choisi. Le champ reste éditable :
        si l'arrondissement exact du commerçant n'est pas dans la liste
        (couverture non exhaustive des 360 arrondissements du Cameroun),
        il peut être saisi librement plutôt que d'en choisir un incorrect."""
        departement = self.co_departement.currentData()
        self.co_arrondissement.clear()
        if departement:
            arrondissements = ARRONDISSEMENTS_CAMEROUN_PAR_DEPARTEMENT.get(departement, [])
            self.co_arrondissement.addItem("— Choisir un arrondissement —", None)
            for arr in arrondissements:
                self.co_arrondissement.addItem(arr, arr)
            self.co_arrondissement.setEnabled(True)
            self.co_arrondissement.setEditText("")
        else:
            self.co_arrondissement.addItem("— Choisir d'abord un département —", None)
            self.co_arrondissement.setEnabled(False)

    def _pick_co_photo(self):
        """Ouvre un sélecteur de fichier pour choisir une photo de profil,
        la copie sous un nom unique dans PHOTOS_DIR (pour ne pas dépendre
        de l'emplacement d'origine du fichier), et affiche un aperçu."""
        chemin, _ = QFileDialog.getOpenFileName(
            self, "Choisir une photo de profil", "",
            "Images (*.png *.jpg *.jpeg *.webp)")
        if not chemin:
            return
        try:
            ext = os.path.splitext(chemin)[1].lower() or ".jpg"
            nom_fichier = f"commercant_{uuid.uuid4().hex}{ext}"
            destination = str(PHOTOS_DIR / nom_fichier)
            shutil.copyfile(chemin, destination)
        except Exception as e:
            logging.getLogger(__name__).warning(f"Copie photo de profil échouée: {e}")
            QMessageBox.warning(self, "Photo de profil",
                                 "Impossible de charger cette image. Veuillez réessayer.")
            return

        pixmap = QPixmap(destination)
        if pixmap.isNull():
            QMessageBox.warning(self, "Photo de profil",
                                 "Le fichier choisi n'est pas une image valide.")
            return

        # Remplace l'ancienne copie éventuelle (évite d'accumuler des fichiers
        # orphelins si l'utilisateur change plusieurs fois de photo).
        if self.co_photo_path and os.path.exists(self.co_photo_path):
            try:
                os.remove(self.co_photo_path)
            except OSError:
                pass

        self.co_photo_path = destination
        pixmap = pixmap.scaled(96, 96, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        rounded = QPixmap(96, 96)
        rounded.fill(Qt.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addEllipse(0, 0, 96, 96)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, pixmap)
        painter.end()
        self.co_photo_preview.setPixmap(rounded)
        self.co_photo_preview.setStyleSheet(
            f"border: 2px solid {COLORS['secondary']}; border-radius: 48px; background: transparent;")
        self.co_btn_remove_photo.setVisible(True)

    def _remove_co_photo(self):
        """Retire la photo choisie et revient à l'aperçu par défaut."""
        if self.co_photo_path and os.path.exists(self.co_photo_path):
            try:
                os.remove(self.co_photo_path)
            except OSError:
                pass
        self.co_photo_path = None
        self.co_photo_preview.setPixmap(QPixmap())
        self.co_photo_preview.setText("👤")
        self.co_photo_preview.setStyleSheet(
            f"border: 2px dashed {COLORS['text_muted']}; border-radius: 48px; "
            f"color: {COLORS['text_muted']}; font-size: 22pt; background: transparent;")
        self.co_btn_remove_photo.setVisible(False)

    def _build_piece_identite_row(self, cle: str, libelle: str, attendre_visage: bool) -> QWidget:
        """Construit une ligne du formulaire pour une pièce d'identité à
        téléverser (ex: "CNI recto (vous)"), avec un bouton de sélection de
        fichier et une étiquette affichant le résultat de la vérification
        par vision par ordinateur (id_vision.py). `cle` identifie la pièce
        dans self.co_pieces_identite (ex: "commercant_recto", "temoin1_verso")."""
        ligne = QWidget()
        row = QHBoxLayout(ligne)
        row.setContentsMargins(0, 0, 0, 0)

        lbl = QLabel(libelle)
        lbl.setMinimumWidth(140)
        row.addWidget(lbl)

        btn = QPushButton("📁 Charger")
        btn.setFlat(True)
        btn.setStyleSheet(f"color: {COLORS['secondary']}; font-size: 8pt;")
        row.addWidget(btn)

        statut = QLabel("Aucun fichier")
        statut.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        statut.setWordWrap(True)
        row.addWidget(statut, stretch=1)

        btn.clicked.connect(
            lambda: self._pick_piece_identite(cle, libelle, attendre_visage, statut))
        return ligne

    def _pick_piece_identite(self, cle: str, libelle: str, attendre_visage: bool,
                              statut: QLabel):
        """Ouvre un sélecteur de fichier pour une pièce d'identité, la copie
        sous un nom unique dans DOCS_ID_DIR, puis la fait analyser par
        l'algorithme de vision par ordinateur (id_vision.analyser_piece_identite).
        En cas d'anomalie détectée (flou, sous/sur-exposition, résolution
        insuffisante), le commerçant est invité à recharger la photo avant de
        poursuivre son inscription."""
        chemin, _ = QFileDialog.getOpenFileName(
            self, f"Charger : {libelle}", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not chemin:
            return
        try:
            ext = os.path.splitext(chemin)[1].lower() or ".jpg"
            nom_fichier = f"{cle}_{uuid.uuid4().hex}{ext}"
            destination = str(DOCS_ID_DIR / nom_fichier)
            shutil.copyfile(chemin, destination)
        except Exception as e:
            logging.getLogger(__name__).warning(f"Copie pièce d'identité échouée: {e}")
            QMessageBox.warning(self, "Pièce d'identité",
                                 "Impossible de charger ce fichier. Veuillez réessayer.")
            return

        if QPixmap(destination).isNull():
            QMessageBox.warning(self, "Pièce d'identité",
                                 "Le fichier choisi n'est pas une image valide.")
            try:
                os.remove(destination)
            except OSError:
                pass
            return

        # Supprime l'ancienne copie éventuelle (évite les fichiers orphelins
        # si le commerçant recharge plusieurs fois la même pièce).
        ancien = self.co_pieces_identite.get(cle)
        if ancien and os.path.exists(ancien):
            try:
                os.remove(ancien)
            except OSError:
                pass

        analyse = id_vision.analyser_piece_identite(destination, attendre_visage=attendre_visage)
        self.co_pieces_identite[cle] = destination

        if not analyse["disponible"]:
            statut.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
            statut.setText("✔ Fichier reçu (vérification automatique indisponible).")
        elif analyse["valide"] and not analyse["messages"]:
            statut.setStyleSheet(f"color: {COLORS['accent']}; font-size: 8pt;")
            statut.setText("✅ Photo conforme.")
        elif analyse["valide"]:
            # Valide malgré un avertissement non bloquant (ex: pas de visage détecté).
            statut.setStyleSheet(f"color: {COLORS['warning']}; font-size: 8pt;")
            statut.setText("⚠ " + " ".join(analyse["messages"]))
        else:
            statut.setStyleSheet(f"color: {COLORS['danger']}; font-size: 8pt;")
            statut.setText("❌ " + " ".join(analyse["messages"]) + " Veuillez recharger la photo.")
            QMessageBox.warning(self, "Photo à reprendre",
                                 "\n".join(analyse["messages"]) +
                                 "\n\nVeuillez recharger une meilleure photo.")

    def _do_register_commercant(self):
        full_name = self.co_full_name.text().strip()
        nom_commerce = self.co_nom_commerce.text().strip()
        secteur = self.co_secteur.currentText().strip()
        type_articles = self.co_type_articles.text().strip()
        telephone = self.co_telephone.text().strip()
        numero_marchand = self.co_numero_marchand.text().strip()
        ville = self.co_ville.text().strip()
        quartier = self.co_quartier.text().strip()
        region = self.co_region.currentData()
        departement = self.co_departement.currentData()
        arrondissement = self.co_arrondissement.currentText().strip()
        if arrondissement.startswith("— "):
            arrondissement = ""
        objectif = self.co_objectif.toPlainText().strip()
        email = self.co_email.text().strip()
        username = self.co_username.text().strip()
        password = self.co_password.text()
        password_confirm = self.co_password_confirm.text()

        if not full_name or not nom_commerce or not ville or not username or not password:
            self.co_lbl_error.setText("Veuillez remplir tous les champs obligatoires.")
            return
        if password != password_confirm:
            self.co_lbl_error.setText("Les mots de passe ne correspondent pas.")
            return

        if not self.co_pieces_identite.get("commercant_recto") or \
           not self.co_pieces_identite.get("commercant_verso"):
            self.co_lbl_error.setText(
                "Veuillez charger le recto et le verso de votre CNI.")
            return

        temoins_noms = {}
        for i in range(1, NB_TEMOINS_REQUIS + 1):
            nom_temoin = self.co_temoin_noms[i].text().strip()
            if not nom_temoin or not self.co_pieces_identite.get(f"temoin{i}_recto") or \
               not self.co_pieces_identite.get(f"temoin{i}_verso"):
                suffixe = "" if NB_TEMOINS_REQUIS == 1 else f" {i}"
                self.co_lbl_error.setText(
                    f"Veuillez renseigner le nom et la CNI (recto/verso) du témoin{suffixe}.")
                return
            temoins_noms[i] = nom_temoin

        self.co_lbl_error.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        self.co_lbl_error.setText("Création du compte en cours...")
        QApplication.processEvents()

        result = db.register_commercant(
            username=username, password=password, full_name=full_name,
            nom_commerce=nom_commerce, ville=ville, secteur_activite=secteur or None,
            type_articles=type_articles or None, quartier=quartier or None,
            telephone=telephone or None, email=email or None,
            numero_marchand=numero_marchand or None, objectif_financement=objectif or None,
            region=region, departement=departement, arrondissement=arrondissement or None,
            photo_profil=self.co_photo_path,
            cni_recto=self.co_pieces_identite.get("commercant_recto"),
            cni_verso=self.co_pieces_identite.get("commercant_verso"),
            temoin1_nom=temoins_noms.get(1),
            temoin1_cni_recto=self.co_pieces_identite.get("temoin1_recto"),
            temoin1_cni_verso=self.co_pieces_identite.get("temoin1_verso"),
            temoin2_nom=temoins_noms.get(2),
            temoin2_cni_recto=self.co_pieces_identite.get("temoin2_recto"),
            temoin2_cni_verso=self.co_pieces_identite.get("temoin2_verso"))

        if result.get("success"):
            self.register_success.emit("commercant", username)
            self.accept()
        else:
            self.co_lbl_error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
            self.co_lbl_error.setText(f"❌ {result.get('error', 'Inscription impossible.')}")


# =============================================================================
# ══════════════════════  PAGE D'ACCUEIL  ══════════════════════════════════════
# =============================================================================

class HomeWindow(QDialog):
    """Page d'accueil affichée avant toute authentification. Tant que
    l'utilisateur ne s'est pas inscrit puis connecté, seule cette page
    (avec un aperçu des fonctionnalités et les options 'Se connecter' /
    'Créer un compte') est visible."""
    login_success = pyqtSignal(dict)

    FEATURES = [
        ("🤖", "Scoring Crédit par IA",
         "Un score de solvabilité calculé automatiquement à partir de l'historique Mobile Money."),
        ("🧑‍💼", "Réseau d'Agents Commerciaux",
         "Suivi du stock de crédit et redistribution entre agents revendeurs Orange/MTN."),
        ("🏦", "Partenaires Financiers",
         "Des institutions financent la conversion en crédit de vente et suivent leurs prêts."),
        ("🔒", "Sécurité & Rapports",
         "Données chiffrées, rapports PDF détaillés et journal d'audit complet."),
    ]

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} - Accueil")
        self.setMinimumSize(640, 620)
        self.resize(700, 660)
        self.setModal(True)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 35, 40, 30)
        layout.setSpacing(14)

        lbl_logo = QLabel("💳")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 46pt;")
        layout.addWidget(lbl_logo)

        lbl_title = QLabel(APP_NAME)
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet(f"font-size: 16pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        lbl_sub = QLabel("Scoring Crédit IA — Plateforme Multi-Rôles")
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 10pt;")
        layout.addWidget(lbl_sub)

        layout.addSpacing(6)

        lbl_apercu = QLabel("Un aperçu de ce que vous pourrez faire :")
        lbl_apercu.setAlignment(Qt.AlignCenter)
        lbl_apercu.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 9pt; font-weight: bold;")
        layout.addWidget(lbl_apercu)

        grid = QGridLayout()
        grid.setSpacing(12)
        for i, (icon, title, desc) in enumerate(self.FEATURES):
            grid.addWidget(self._build_feature_card(icon, title, desc), i // 2, i % 2)
        layout.addLayout(grid)

        layout.addSpacing(6)

        btn_login = QPushButton("  🔐  SE CONNECTER")
        btn_login.setObjectName("btn_secondary")
        btn_login.setFixedHeight(46)
        btn_login.clicked.connect(self._open_login)
        layout.addWidget(btn_login)

        btn_register = QPushButton("  📝  CRÉER UN COMPTE")
        btn_register.setFixedHeight(46)
        btn_register.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['bg_input']};
                color: {COLORS['text_light']};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                border-color: {COLORS['secondary']};
            }}
        """)
        btn_register.clicked.connect(self._open_register)
        layout.addWidget(btn_register)

        lbl_version = QLabel(f"v{APP_VERSION}")
        lbl_version.setAlignment(Qt.AlignCenter)
        lbl_version.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        layout.addWidget(lbl_version)

    def _build_feature_card(self, icon: str, title: str, desc: str) -> QWidget:
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: {COLORS['bg_input']};
                border: 1px solid {COLORS['border']};
                border-radius: 8px;
            }}
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        top = QHBoxLayout()
        lbl_icon = QLabel(icon)
        lbl_icon.setStyleSheet("font-size: 20pt; border: none;")
        top.addWidget(lbl_icon)
        lbl_title = QLabel(title)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet(f"font-weight: bold; font-size: 10pt; color: {COLORS['text_light']}; border: none;")
        top.addWidget(lbl_title, stretch=1)
        layout.addLayout(top)

        lbl_desc = QLabel(desc)
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt; border: none;")
        layout.addWidget(lbl_desc)
        return card

    def _open_login(self, prefill_username: str = None):
        login = LoginWindow(prefill_username=prefill_username)
        login.setStyleSheet(get_stylesheet())
        login.login_success.connect(self._on_authenticated)
        if login.exec_() == QDialog.Accepted:
            self.accept()

    def _open_register(self):
        reg = RegisterWindow()
        reg.setStyleSheet(get_stylesheet())
        reg.register_success.connect(self._on_registered)
        reg.exec_()

    def _on_registered(self, role: str, username: str):
        role_labels = {"agent": "agent commercial", "partenaire": "partenaire",
                       "commercant": "commerçant"}
        role_label = role_labels.get(role, "partenaire")
        QMessageBox.information(
            self, "Compte créé",
            f"Votre compte {role_label} a été créé avec succès. Vous pouvez maintenant vous connecter."
        )
        self._open_login(prefill_username=username)

    def _on_authenticated(self, user_session: dict):
        self.login_success.emit(user_session)


# =============================================================================
# ══════════════════════  ESPACE CLIENT (client_user / admin_user)  ═══════════
# =============================================================================

class ClientUserWindow(QMainWindow):
    """Interface dédiée au client (role=client_user) et à l'admin en mode utilisateur (role=admin_user)."""
    def __init__(self, user_session: dict):
        super().__init__()
        self.user_session = user_session
        self.client = db.get_client_by_user_id(user_session["id"])
        role = user_session.get("role", "")
        suffix = "Espace Administrateur (Mode Utilisateur)" if role == "admin_user" else "Espace Client"
        self.setWindowTitle(f"{APP_NAME} — {suffix}")
        self.setMinimumSize(1000, 680)
        self._setup_ui()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        sidebar = QFrame()
        sidebar.setFixedWidth(200)
        sidebar.setStyleSheet(f"QFrame {{ background-color: {COLORS['bg_card']}; border-right: 1px solid {COLORS['border']}; }}")
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(10, 15, 10, 15)
        sb_layout.setSpacing(5)

        lbl_logo = QLabel("💳")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 28pt;")
        sb_layout.addWidget(lbl_logo)

        _sidebar_title = ("Espace Admin\n(Mode Utilisateur)"
                          if self.user_session.get("role") == "admin_user"
                          else "Espace Client")
        lbl_app = QLabel(_sidebar_title)
        lbl_app.setAlignment(Qt.AlignCenter)
        lbl_app.setWordWrap(True)
        lbl_app.setStyleSheet(f"color: {COLORS['secondary']}; font-weight: bold; font-size: 10pt;")
        sb_layout.addWidget(lbl_app)

        sep = QFrame(); sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"color: {COLORS['border']};")
        sb_layout.addWidget(sep)

        nav_items = self._nav_items()
        self.nav_buttons = {}
        for icon, label, key in nav_items:
            btn = QPushButton(f"  {icon}  {label}")
            btn.setCheckable(True)
            btn.setFixedHeight(40)
            btn.setStyleSheet(f"""
                QPushButton {{ background-color: transparent; color: {COLORS['text_muted']};
                    border: none; border-radius: 6px; text-align: left; padding-left: 10px; font-size: 10pt; }}
                QPushButton:hover {{ background-color: {COLORS['bg_input']}; color: {COLORS['text_light']}; }}
                QPushButton:checked {{ background-color: {COLORS['primary']}; color: white; font-weight: bold; }}
            """)
            btn.clicked.connect(lambda checked, k=key: self._navigate(k))
            sb_layout.addWidget(btn)
            self.nav_buttons[key] = btn

        sb_layout.addStretch()

        nom_client = self.client["prenom"] + " " + self.client["nom"] if self.client else "—"
        lbl_user = QLabel(f"👤 {nom_client}")
        lbl_user.setWordWrap(True)
        lbl_user.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt; padding: 5px;")
        sb_layout.addWidget(lbl_user)

        sb_layout.addWidget(build_sidebar_lang_switcher(self))

        self.btn_logout_client = QPushButton(t("nav_logout"))
        self.btn_logout_client.setObjectName("btn_flat")
        self.btn_logout_client.clicked.connect(self._logout)
        sb_layout.addWidget(self.btn_logout_client)

        self.btn_delete_account = QPushButton("🗑️  Supprimer mon compte")
        self.btn_delete_account.setObjectName("btn_flat")
        self.btn_delete_account.clicked.connect(self._demander_suppression)
        sb_layout.addWidget(self.btn_delete_account)

        main_layout.addWidget(sidebar)

        # Stack
        self.stack = QStackedWidget()
        self.stack.setContentsMargins(15, 15, 15, 15)
        main_layout.addWidget(self.stack)

        self._build_pages()
        self._navigate("score")

    # ── Points d'extension pour les sous-classes (ex: CommercantWindow) ──
    def _nav_items(self):
        return [
            ("📊", t("nav_score"), "score"),
            ("💳", t("nav_transactions"), "transactions"),
            ("✉️", t("nav_message"), "message"),
            ("📥", t("nav_inbox"), "inbox"),
            ("📄", t("nav_rapport"), "rapport"),
        ]

    def _build_pages(self):
        self.page_score = ClientScorePage(self.user_session, self.client)
        self.page_transactions = ClientTransactionsPage(self.user_session, self.client)
        self.page_message = ClientMessagePage(self.user_session, self.client)
        self.page_inbox = ClientInboxPage(self.user_session, self.client)
        self.page_rapport = ClientRapportPage(self.user_session, self.client)

        self.stack.addWidget(self.page_score)
        self.stack.addWidget(self.page_transactions)
        self.stack.addWidget(self.page_message)
        self.stack.addWidget(self.page_inbox)
        self.stack.addWidget(self.page_rapport)

    def _page_index_map(self):
        return {"score": 0, "transactions": 1, "message": 2, "inbox": 3, "rapport": 4}

    def _refreshable_pages(self):
        return {"score": self.page_score, "transactions": self.page_transactions,
                "inbox": self.page_inbox, "rapport": self.page_rapport}

    def _navigate(self, key):
        pages = self._page_index_map()
        self.stack.setCurrentIndex(pages.get(key, 0))
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == key)
        page = self._refreshable_pages().get(key)
        if page is not None and hasattr(page, "refresh"):
            page.refresh()

    def _logout(self):
        db.invalidate_session(self.user_session.get("token"))
        db.log_audit(self.user_session["id"], "LOGOUT")
        self.close()
        home = HomeWindow()
        home.setStyleSheet(get_stylesheet())
        home.login_success.connect(_on_login_success)
        if home.exec_() != QDialog.Accepted:
            QApplication.quit()

    def _demander_suppression(self):
        if not self.client:
            QMessageBox.warning(self, "Erreur", "Aucun profil client associé à ce compte.")
            return
        reply = QMessageBox.question(
            self, "Suppression de compte",
            "Voulez-vous demander la suppression définitive de votre compte\n"
            "et de toutes vos données personnelles ?\n\n"
            "Un administrateur traitera votre demande. La suppression effective\n"
            "n'est pas immédiate et ne pourra plus être annulée une fois validée.",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            db.demander_suppression_compte(self.client["id"], demandeur_id=self.user_session["id"])
            QMessageBox.information(
                self, "Demande enregistrée",
                "Votre demande de suppression a été transmise à l'administrateur.")

    def _on_change_language(self, lang: str):
        """Déclenché par le sélecteur FR/EN de la barre latérale (Client/Commerçant)."""
        apply_language_globally(lang)

    def _refresh_language(self):
        """Met à jour tous les textes de la fenêtre client selon la langue courante."""
        sync_sidebar_lang_switcher(self)
        nav_labels = {
            "score": ("📊", t("nav_score")),
            "transactions": ("💳", t("nav_transactions")),
            "financement": ("💰", t("nav_financement")),
            "message": ("✉️", t("nav_message")),
            "inbox": ("📥", t("nav_inbox")),
            "rapport": ("📄", t("nav_rapport")),
        }
        for key, (icon, label) in nav_labels.items():
            if key in self.nav_buttons:
                self.nav_buttons[key].setText(f"  {icon}  {label}")
        if hasattr(self, 'btn_logout_client'):
            self.btn_logout_client.setText(t("nav_logout"))
        # Propager aux pages
        for page in self._refreshable_pages().values():
            if hasattr(page, 'retranslate_ui'):
                page.retranslate_ui()
        if hasattr(self, 'page_message') and hasattr(self.page_message, 'retranslate_ui'):
            self.page_message.retranslate_ui()
        if hasattr(self, 'page_financement') and hasattr(self.page_financement, 'retranslate_ui'):
            self.page_financement.retranslate_ui()


class ClientScorePage(QWidget):
    def __init__(self, user_session, client, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.client = client
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self.lbl_page_title = QLabel(t("score_title"))
        self.lbl_page_title.setObjectName("section_title")
        layout.addWidget(self.lbl_page_title)

        if not self.client:
            layout.addWidget(QLabel(t("score_no_profile")))
            return

        # Zone principale
        content = QHBoxLayout()

        # Jauge score
        gauge_frame = QFrame()
        gauge_frame.setStyleSheet(f"QFrame {{ background-color: {COLORS['bg_card']}; border: 1px solid {COLORS['border']}; border-radius: 8px; }}")
        gauge_layout = QVBoxLayout(gauge_frame)
        gauge_layout.setAlignment(Qt.AlignCenter)

        self.gauge = ScoreGauge(self.client.get("score_actuel", 0))
        gauge_layout.addWidget(self.gauge, alignment=Qt.AlignCenter)

        self.lbl_score_info = QLabel(t("score_calc_sys"))
        self.lbl_score_info.setAlignment(Qt.AlignCenter)
        self.lbl_score_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        gauge_layout.addWidget(self.lbl_score_info)

        self.btn_calc = QPushButton(t("score_calc_btn"))
        self.btn_calc.setObjectName("btn_secondary")
        self.btn_calc.setFixedHeight(36)
        self.btn_calc.clicked.connect(self._calculer_score)
        gauge_layout.addWidget(self.btn_calc)

        gauge_frame.setMinimumWidth(280)
        content.addWidget(gauge_frame)

        # Détails score
        right = QVBoxLayout()

        # Cards
        cards_layout = QHBoxLayout()
        self.card_plafond = StatCard(t("score_card_plafond"), "—", CURRENCY, COLORS["secondary"])
        self.card_taux = StatCard(t("score_card_taux"), "—", "%", COLORS["info"])
        self.card_cat = StatCard(t("score_card_cat"), "—", "", COLORS["accent"])
        for c in [self.card_plafond, self.card_taux, self.card_cat]:
            cards_layout.addWidget(c)
        right.addLayout(cards_layout)

        # Recommandations
        self.grp_reco = QGroupBox(t("score_reco_group"))
        reco_layout = QVBoxLayout(self.grp_reco)
        self.lbl_reco = QLabel("Chargement...")
        self.lbl_reco.setWordWrap(True)
        self.lbl_reco.setStyleSheet(f"color: {COLORS['text_muted']}; padding: 5px;")
        reco_layout.addWidget(self.lbl_reco)
        right.addWidget(self.grp_reco)

        # Composantes
        self.grp_comp = QGroupBox(t("score_comp_group"))
        comp_layout = QVBoxLayout(self.grp_comp)
        self.table_comp = QTableWidget(0, 3)
        self.table_comp.setHorizontalHeaderLabels(t("score_comp_cols"))
        self.table_comp.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_comp.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_comp.setMaximumHeight(180)
        comp_layout.addWidget(self.table_comp)
        right.addWidget(self.grp_comp)

        content.addLayout(right)
        layout.addLayout(content)

    def _calculer_score(self):
        if not self.client:
            return
        self.btn_calc.setEnabled(False)
        self.btn_calc.setText("⏳ Calcul en cours...")
        self.worker = ScoreWorker(self.client["id"], self.user_session["id"])
        self.worker.result_ready.connect(self._on_score_ready)
        self.worker.error.connect(self._on_score_error)
        self.worker.start()

    def _on_score_ready(self, result):
        self.btn_calc.setEnabled(True)
        self.btn_calc.setText("🧠  Calculer Mon Score")
        score = result["score"]
        self.gauge.set_score(score)
        cat = result.get("categorie", "—")
        plafond = result.get("plafond_credit", 0)
        QMessageBox.information(self, "Score Calculé",
            f"✅ Votre score : {score} / 1000\n"
            f"Catégorie : {cat}\n"
            f"Plafond crédit : {plafond:,.0f} FCFA\n\n"
            f"Vous pouvez maintenant demander votre rapport officiel.")
        self.refresh()

    def _on_score_error(self, error_msg):
        self.btn_calc.setEnabled(True)
        self.btn_calc.setText("🧠  Calculer Mon Score")
        QMessageBox.critical(self, "Erreur", f"Erreur lors du calcul : {error_msg}")

    def refresh(self):
        if not self.client:
            return
        self.client = db.get_client_by_id(self.client["id"])
        score = self.client.get("score_actuel", 0)
        self.gauge.set_score(score)

        latest = db.get_latest_score(self.client["id"])
        if latest:
            plafond = latest.get("plafond_credit", 0) or 0
            taux = latest.get("taux_interet")
            cat = latest.get("categorie", "—")
            self.card_plafond.update_value(f"{plafond:,.0f}")
            self.card_taux.update_value(f"{taux}%" if taux else "N/A")
            self.card_cat.update_value(cat)
            self.lbl_score_info.setText(f"Calculé le {latest['calcule_le'][:10]}")

            try:
                details = json.loads(latest.get("details_json") or "{}")
                recos = details.get("recommandations", [])
                if recos:
                    self.lbl_reco.setText("\n".join(f"• {r}" for r in recos))
                else:
                    self.lbl_reco.setText("✅ Excellent profil ! Continuez sur cette lancée.")

                composantes = details.get("composantes", {})
                self.table_comp.setRowCount(0)
                total = max(sum(composantes.values()), 1)
                for comp, pts in composantes.items():
                    r = self.table_comp.rowCount()
                    self.table_comp.insertRow(r)
                    self.table_comp.setItem(r, 0, QTableWidgetItem(comp))
                    item_pts = QTableWidgetItem(str(pts))
                    item_pts.setTextAlignment(Qt.AlignCenter)
                    self.table_comp.setItem(r, 1, item_pts)
                    item_p = QTableWidgetItem(f"{pts/total*100:.1f}%")
                    item_p.setTextAlignment(Qt.AlignCenter)
                    self.table_comp.setItem(r, 2, item_p)
            except Exception:
                pass
        else:
            self.lbl_reco.setText("Aucun score calculé pour le moment. Contactez votre gestionnaire.")

    def retranslate_ui(self):
        if hasattr(self, 'lbl_page_title'):
            self.lbl_page_title.setText(t("score_title"))
        if hasattr(self, 'btn_calc') and self.btn_calc.isEnabled():
            self.btn_calc.setText(t("score_calc_btn"))
        if hasattr(self, 'card_plafond'):
            self.card_plafond.retranslate(t("score_card_plafond"), CURRENCY)
            self.card_taux.retranslate(t("score_card_taux"), "%")
            self.card_cat.retranslate(t("score_card_cat"), "")
        if hasattr(self, 'grp_reco'):
            self.grp_reco.setTitle(t("score_reco_group"))
        if hasattr(self, 'grp_comp'):
            self.grp_comp.setTitle(t("score_comp_group"))
            self.table_comp.setHorizontalHeaderLabels(t("score_comp_cols"))


class SimulerTransactionsDialog(QDialog):
    """Petite boîte de dialogue permettant au commerçant de paramétrer une
    simulation de paiements/retraits marchands fictifs (quand il n'a pas
    encore de fichier CSV/Excel réel à importer)."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("tx_simulate_dialog_title"))
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)

        lbl_intro = QLabel(t("tx_simulate_dialog_intro"))
        lbl_intro.setWordWrap(True)
        lbl_intro.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_intro)

        form = QFormLayout()
        self.sp_paiements = QSpinBox()
        self.sp_paiements.setRange(0, 2000)
        self.sp_paiements.setValue(40)
        form.addRow(t("tx_simulate_nb_paiements"), self.sp_paiements)

        self.sp_retraits = QSpinBox()
        self.sp_retraits.setRange(0, 2000)
        self.sp_retraits.setValue(15)
        form.addRow(t("tx_simulate_nb_retraits"), self.sp_retraits)

        self.sp_jours = QSpinBox()
        self.sp_jours.setRange(7, 730)
        self.sp_jours.setValue(90)
        form.addRow(t("tx_simulate_period"), self.sp_jours)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.btn_ok = QPushButton(t("tx_simulate_ok_btn"))
        self.btn_ok.setObjectName("btn_primary")
        self.btn_ok.clicked.connect(self.accept)
        buttons.addButton(self.btn_ok, QDialogButtonBox.AcceptRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple:
        return self.sp_paiements.value(), self.sp_retraits.value(), self.sp_jours.value()


class ClientTransactionsPage(QWidget):
    def __init__(self, user_session, client, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.client = client
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.lbl_page_title = QLabel(t("tx_title"))
        self.lbl_page_title.setObjectName("section_title")
        layout.addWidget(self.lbl_page_title)

        if not self.client:
            layout.addWidget(QLabel(t("tx_no_profile")))
            return

        self.lbl_import_intro = QLabel(t("tx_import_intro"))
        self.lbl_import_intro.setWordWrap(True)
        self.lbl_import_intro.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(self.lbl_import_intro)

        actions = QHBoxLayout()
        self.btn_import = QPushButton(t("tx_import_btn"))
        self.btn_import.setObjectName("btn_secondary")
        self.btn_import.clicked.connect(self._importer_fichier)
        actions.addWidget(self.btn_import)

        self.btn_simulate = QPushButton(t("tx_simulate_btn"))
        self.btn_simulate.setObjectName("btn_secondary")
        self.btn_simulate.clicked.connect(self._simuler_transactions)
        actions.addWidget(self.btn_simulate)

        actions.addStretch()
        layout.addLayout(actions)

        self.lbl_stats = QLabel("Chargement...")
        self.lbl_stats.setStyleSheet(f"color: {COLORS['text_muted']};")
        layout.addWidget(self.lbl_stats)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(t("tx_cols"))
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.table)
        self.refresh()

    def retranslate_ui(self):
        if hasattr(self, 'lbl_page_title'):
            self.lbl_page_title.setText(t("tx_title"))
        if hasattr(self, 'table'):
            self.table.setHorizontalHeaderLabels(t("tx_cols"))
        if hasattr(self, 'lbl_import_intro'):
            self.lbl_import_intro.setText(t("tx_import_intro"))
        if hasattr(self, 'btn_import'):
            self.btn_import.setText(t("tx_import_btn"))
            self.btn_simulate.setText(t("tx_simulate_btn"))

    def _importer_fichier(self):
        chemin, _ = QFileDialog.getOpenFileName(
            self, t("tx_import_dialog_title"), "", t("tx_import_dialog_filter"))
        if not chemin:
            return
        try:
            resultat = tx_import.importer_transactions_client(chemin, self.client["id"])
        except Exception as e:
            QMessageBox.critical(self, t("tx_import_error_title"), str(e))
            return

        msg = t("tx_import_success_msg", resultat["lignes_importees"], resultat["lignes_traitees"])
        erreurs = resultat.get("erreurs", [])
        if erreurs:
            msg += t("tx_import_errors_msg", len(erreurs))
        QMessageBox.information(self, t("tx_import_success_title"), msg)

        if erreurs:
            detail = "\n".join(f"Ligne {e['ligne']} : {e['erreur']}" for e in erreurs[:50])
            detail_box = QMessageBox(self)
            detail_box.setWindowTitle(t("tx_import_errors_detail_title"))
            detail_box.setText(detail)
            detail_box.setIcon(QMessageBox.Warning)
            detail_box.exec_()

        self.refresh()
        if resultat["lignes_importees"] > 0:
            QMessageBox.information(self, t("tx_title"), t("tx_after_action_hint"))

    def _simuler_transactions(self):
        dialog = SimulerTransactionsDialog(self)
        if dialog.exec_() != QDialog.Accepted:
            return
        nb_paiements, nb_retraits, jours = dialog.values()
        try:
            nb = tx_import.simuler_transactions_marchand(
                self.client["id"], nb_paiements=nb_paiements,
                nb_retraits=nb_retraits, jours=jours)
        except Exception as e:
            QMessageBox.critical(self, t("tx_import_error_title"), str(e))
            return
        self.refresh()
        QMessageBox.information(self, t("tx_simulate_success_title"),
                                 t("tx_simulate_success_msg", nb))

    def refresh(self):
        if not self.client:
            return
        transactions = db.get_client_transactions(self.client["id"], 300)
        self.table.setRowCount(0)
        for tx in transactions:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(tx["date_transaction"][:16]))
            self.table.setItem(row, 1, QTableWidgetItem(tx["type_transaction"]))
            montant = f"{tx['montant']:,.0f}"
            item_m = QTableWidgetItem(montant)
            item_m.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if tx["type_transaction"] in ["Dépôt", "Transfert reçu"]:
                item_m.setForeground(QColor(COLORS["accent"]))
            else:
                item_m.setForeground(QColor(COLORS["danger"]))
            self.table.setItem(row, 2, item_m)
            solde = f"{tx['solde_apres']:,.0f}" if tx.get("solde_apres") else "—"
            self.table.setItem(row, 3, QTableWidgetItem(solde))
            self.table.setItem(row, 4, QTableWidgetItem(tx.get("operateur", "—")))
            self.table.setItem(row, 5, QTableWidgetItem(tx.get("reference", "—")))
        self.lbl_stats.setText(t("tx_count", len(transactions)))


class ClientMessagePage(QWidget):
    def __init__(self, user_session, client, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.client = client
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self.lbl_page_title = QLabel(t("msg_title"))
        self.lbl_page_title.setObjectName("section_title")
        layout.addWidget(self.lbl_page_title)

        self.lbl_info = QLabel(t("msg_info"))
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet(f"color: {COLORS['text_muted']}; padding: 8px; "
                           f"background-color: {COLORS['bg_card']}; border-radius: 6px;")
        layout.addWidget(self.lbl_info)

        # Formulaire message
        self.grp_form = QGroupBox(t("msg_form_group"))
        form_layout = QFormLayout(self.grp_form)
        form_layout.setSpacing(10)

        self.f_sujet = QLineEdit()
        self.f_sujet.setPlaceholderText(t("msg_sujet_ph"))
        self.f_sujet.setText(t("msg_sujet_default"))
        form_layout.addRow(t("msg_sujet_lbl"), self.f_sujet)

        self.f_message = QTextEdit()
        self.f_message.setPlaceholderText(t("msg_contenu_ph"))
        self.f_message.setMaximumHeight(100)
        self.f_message.setPlainText(t("msg_contenu_default"))
        form_layout.addRow(t("msg_contenu_lbl"), self.f_message)

        self.btn_envoyer = QPushButton(t("msg_send_btn"))
        self.btn_envoyer.setObjectName("btn_secondary")
        self.btn_envoyer.clicked.connect(self._envoyer)
        form_layout.addRow("", self.btn_envoyer)
        layout.addWidget(self.grp_form)

        # Historique messages
        self.grp_hist = QGroupBox(t("msg_hist_group"))
        hist_layout = QVBoxLayout(self.grp_hist)
        self.table_msgs = QTableWidget(0, 3)
        self.table_msgs.setHorizontalHeaderLabels(t("msg_hist_cols"))
        self.table_msgs.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_msgs.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_msgs.setMaximumHeight(200)
        hist_layout.addWidget(self.table_msgs)
        layout.addWidget(self.grp_hist)
        layout.addStretch()

        self._load_messages()

    def retranslate_ui(self):
        self.lbl_page_title.setText(t("msg_title"))
        self.lbl_info.setText(t("msg_info"))
        self.grp_form.setTitle(t("msg_form_group"))
        self.btn_envoyer.setText(t("msg_send_btn"))
        self.grp_hist.setTitle(t("msg_hist_group"))
        self.table_msgs.setHorizontalHeaderLabels(t("msg_hist_cols"))
        # Mettre à jour les placeholders
        self.f_sujet.setPlaceholderText(t("msg_sujet_ph"))
        self.f_message.setPlaceholderText(t("msg_contenu_ph"))

    def _envoyer(self):
        sujet = self.f_sujet.text().strip()
        contenu = self.f_message.toPlainText().strip()
        if not contenu:
            QMessageBox.warning(self, "Erreur", t("msg_empty_error"))
            return
        client_id = self.client["id"] if self.client else None
        db.envoyer_message(self.user_session["id"], client_id, sujet, contenu)
        QMessageBox.information(self, "Envoyé", t("msg_sent_ok"))
        self.f_message.clear()
        self._load_messages()

    def _load_messages(self):
        messages = db.get_messages_client(self.user_session["id"])
        self.table_msgs.setRowCount(0)
        for msg in messages:
            r = self.table_msgs.rowCount()
            self.table_msgs.insertRow(r)
            self.table_msgs.setItem(r, 0, QTableWidgetItem(msg["created_at"][:16]))
            self.table_msgs.setItem(r, 1, QTableWidgetItem(msg.get("sujet", "—")))
            statut = t("msg_read") if msg["lu"] else t("msg_pending")
            item_s = QTableWidgetItem(statut)
            item_s.setForeground(QColor(COLORS["accent"] if msg["lu"] else COLORS["warning"]))
            self.table_msgs.setItem(r, 2, item_s)


# =============================================================================
# ══════  PAGES CLIENT : INBOX + RAPPORT PDF  ═══════════════════════
# =============================================================================

class ClientInboxPage(QWidget):
    """Page 'Messages Reçus' pour le client : messages envoyés par l'admin."""
    def __init__(self, user_session, client, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.client = client
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self.lbl_page_title = QLabel(t("inbox_title"))
        self.lbl_page_title.setObjectName("section_title")
        layout.addWidget(self.lbl_page_title)

        self.lbl_info = QLabel(t("inbox_info"))
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet(
            f"color: {COLORS['text_muted']}; padding: 8px; "
            f"background-color: {COLORS['bg_card']}; border-radius: 6px;")
        layout.addWidget(self.lbl_info)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(t("inbox_cols"))
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.clicked.connect(self._on_msg_clicked)
        layout.addWidget(self.table)

        self.grp_detail = QGroupBox(t("inbox_detail_group"))
        detail_layout = QVBoxLayout(self.grp_detail)
        self.lbl_detail = QLabel(t("inbox_click_hint"))
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setStyleSheet(
            f"color: {COLORS['text_muted']}; padding: 10px; "
            f"background-color: {COLORS['bg_input']}; border-radius: 6px;")
        self.lbl_detail.setMinimumHeight(80)
        detail_layout.addWidget(self.lbl_detail)
        layout.addWidget(self.grp_detail)

        self.refresh()

    def retranslate_ui(self):
        self.lbl_page_title.setText(t("inbox_title"))
        self.lbl_info.setText(t("inbox_info"))
        self.table.setHorizontalHeaderLabels(t("inbox_cols"))
        self.grp_detail.setTitle(t("inbox_detail_group"))

    def refresh(self):
        messages = db.get_messages_recus_client(self.user_session["id"])
        self.table.setRowCount(0)
        for msg in messages:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(msg["created_at"][:16]))
            self.table.setItem(r, 1, QTableWidgetItem(
                msg.get("expediteur_nom", "Administrateur")))
            self.table.setItem(r, 2, QTableWidgetItem(msg.get("sujet", "—")))
            lu = msg.get("lu", 0)
            item_s = QTableWidgetItem(t("msg_read") if lu else t("inbox_new"))
            item_s.setForeground(QColor(
                COLORS["text_muted"] if lu else COLORS["accent"]))
            self.table.setItem(r, 3, item_s)
            if not lu:
                for col in range(4):
                    if self.table.item(r, col):
                        self.table.item(r, col).setFont(QFont("", 10, QFont.Bold))
            self.table.item(r, 0).setData(Qt.UserRole, msg)

    def _on_msg_clicked(self, index):
        row = index.row()
        item = self.table.item(row, 0)
        if not item:
            return
        msg = item.data(Qt.UserRole)
        if not msg:
            return
        self.lbl_detail.setStyleSheet(
            f"color: {COLORS['text_light']}; padding: 10px; "
            f"background-color: {COLORS['bg_input']}; border-radius: 6px;")
        self.lbl_detail.setText(
            f"De : {msg.get('expediteur_nom', 'Admin')}   |   "
            f"Le : {msg['created_at'][:16]}\n\n"
            f"{msg.get('contenu', '')}")
        # Marquer lu
        if not msg.get("lu"):
            db.marquer_message_lu(msg["id"])
            self.refresh()


class ClientRapportPage(QWidget):
    """Page 'Mon Rapport PDF' : affiche et permet le téléchargement du rapport signé."""
    def __init__(self, user_session, client, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.client = client
        self._rapport = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)
        layout.setAlignment(Qt.AlignTop)

        self.lbl_page_title = QLabel(t("rapport_title"))
        self.lbl_page_title.setObjectName("section_title")
        layout.addWidget(self.lbl_page_title)

        self.frame_rapport = QFrame()
        self.frame_rapport.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_card']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; }}")
        frame_layout = QVBoxLayout(self.frame_rapport)
        frame_layout.setContentsMargins(20, 20, 20, 20)
        frame_layout.setSpacing(12)

        self.lbl_status = QLabel(t("rapport_no_report"))
        self.lbl_status.setAlignment(Qt.AlignCenter)
        self.lbl_status.setStyleSheet(
            f"font-size: 11pt; color: {COLORS['text_muted']}; padding: 10px;")
        self.lbl_status.setWordWrap(True)
        frame_layout.addWidget(self.lbl_status)

        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        self.lbl_info.setAlignment(Qt.AlignCenter)
        frame_layout.addWidget(self.lbl_info)

        self.btn_telecharger = QPushButton(t("rapport_dl_btn"))
        self.btn_telecharger.setObjectName("btn_secondary")
        self.btn_telecharger.setFixedHeight(46)
        self.btn_telecharger.setEnabled(False)
        self.btn_telecharger.clicked.connect(self._telecharger)
        frame_layout.addWidget(self.btn_telecharger)

        layout.addWidget(self.frame_rapport)

        self.info_box = QLabel(t("rapport_info"))
        self.info_box.setWordWrap(True)
        self.info_box.setStyleSheet(
            f"color: {COLORS['text_muted']}; padding: 10px; "
            f"background-color: {COLORS['bg_card']}; border-radius: 6px; font-size: 9pt;")
        layout.addWidget(self.info_box)

    def retranslate_ui(self):
        self.lbl_page_title.setText(t("rapport_title"))
        self.btn_telecharger.setText(t("rapport_dl_btn"))
        self.info_box.setText(t("rapport_info"))

    def refresh(self):
        if not self.client:
            return
        self._rapport = db.get_rapport_signe_for_client(self.client["id"])
        if self._rapport and self._rapport.get("rapport_signe_path"):
            path = self._rapport["rapport_signe_path"]
            exists = os.path.exists(path)
            score = self._rapport.get("score", "—")
            cat = self._rapport.get("categorie", "—")
            signe_le = (self._rapport.get("signe_le") or "")[:16]
            admin_nom = self._rapport.get("admin_nom", "Administrateur")
            if exists:
                self.lbl_status.setText(
                    f"✅ Rapport disponible\n\nScore : {score} / 1000  —  {cat}")
                self.lbl_status.setStyleSheet(
                    f"font-size: 12pt; font-weight: bold; color: {COLORS['accent']}; padding: 10px;")
                self.lbl_info.setText(
                    f"Signé le {signe_le} par {admin_nom}")
                self.btn_telecharger.setEnabled(True)
            else:
                self.lbl_status.setText("⚠️ Rapport généré mais fichier introuvable sur le serveur.")
                self.btn_telecharger.setEnabled(False)
        else:
            self.lbl_status.setText(
                "⏳ Aucun rapport signé disponible.\n\n"
                "Faites une demande via la page « Demander Rapport ».")
            self.lbl_status.setStyleSheet(
                f"font-size: 11pt; color: {COLORS['text_muted']}; padding: 10px;")
            self.lbl_info.setText("")
            self.btn_telecharger.setEnabled(False)

    def _telecharger(self):
        if not self._rapport:
            return
        src = self._rapport.get("rapport_signe_path", "")
        if not src or not os.path.exists(src):
            QMessageBox.warning(self, "Erreur", t("rapport_not_found"))
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, t("rapport_save_dlg"),
            os.path.basename(src), "PDF (*.pdf)")
        if dest:
            import shutil
            shutil.copy2(src, dest)
            QMessageBox.information(self, t("rapport_title"), t("rapport_saved", dest))
            db.log_audit(self.user_session["id"], "RAPPORT_TELECHARGE",
                         "credit_scores", self._rapport.get("id"))


# =============================================================================
# ══════  ESPACE COMMERÇANT : FINANCEMENT POUR ÉLARGIR SES ARTICLES  ══════════
# =============================================================================

class ClientFinancementPage(QWidget):
    """Page dédiée au commerçant : demander un financement auprès des
    partenaires (banques/IMF) pour élargir ses articles (stock de
    marchandises), en s'appuyant sur l'historique de ses transactions
    (dépôts/retraits qu'il effectue régulièrement)."""
    def __init__(self, user_session, client, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.client = client
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self.lbl_page_title = QLabel(t("financement_title"))
        self.lbl_page_title.setObjectName("section_title")
        layout.addWidget(self.lbl_page_title)

        self.lbl_info = QLabel(t("financement_info"))
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet(
            f"color: {COLORS['text_muted']}; padding: 8px; "
            f"background-color: {COLORS['bg_card']}; border-radius: 6px;")
        layout.addWidget(self.lbl_info)

        if not self.client:
            layout.addWidget(QLabel(t("score_no_profile")))
            return

        self.lbl_score_hint = QLabel(t("financement_score_hint"))
        self.lbl_score_hint.setWordWrap(True)
        self.lbl_score_hint.setStyleSheet(f"color: {COLORS['warning']}; font-size: 9pt;")
        layout.addWidget(self.lbl_score_hint)

        # Formulaire de demande
        self.grp_form = QGroupBox(t("financement_form_group"))
        form_layout = QFormLayout(self.grp_form)
        form_layout.setSpacing(10)

        self.f_fournisseur = QComboBox()
        form_layout.addRow(t("financement_fournisseur_lbl"), self.f_fournisseur)
        self._charger_fournisseurs()

        self.f_montant = QDoubleSpinBox()
        self.f_montant.setRange(0, 100_000_000)
        self.f_montant.setDecimals(0)
        self.f_montant.setSingleStep(5000)
        self.f_montant.setSuffix(" FCFA")
        form_layout.addRow(t("financement_montant_lbl"), self.f_montant)

        self.f_duree = QSpinBox()
        self.f_duree.setRange(1, 60)
        self.f_duree.setValue(6)
        self.f_duree.setSuffix(" mois")
        form_layout.addRow(t("financement_duree_lbl"), self.f_duree)

        self.f_articles = QTextEdit()
        self.f_articles.setPlaceholderText(t("financement_articles_ph"))
        self.f_articles.setMaximumHeight(70)
        form_layout.addRow(t("financement_articles_lbl"), self.f_articles)

        self.f_motif = QTextEdit()
        self.f_motif.setPlaceholderText(t("financement_motif_ph"))
        self.f_motif.setMaximumHeight(70)
        form_layout.addRow(t("financement_motif_lbl"), self.f_motif)

        self.btn_envoyer = QPushButton(t("financement_send_btn"))
        self.btn_envoyer.setObjectName("btn_secondary")
        self.btn_envoyer.clicked.connect(self._envoyer)
        form_layout.addRow("", self.btn_envoyer)
        layout.addWidget(self.grp_form)

        # Historique des demandes
        self.grp_hist = QGroupBox(t("financement_hist_group"))
        hist_layout = QVBoxLayout(self.grp_hist)
        self.table_hist = QTableWidget(0, 6)
        self.table_hist.setHorizontalHeaderLabels(t("financement_hist_cols"))
        self.table_hist.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table_hist.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_hist.setMaximumHeight(220)
        hist_layout.addWidget(self.table_hist)
        layout.addWidget(self.grp_hist)
        layout.addStretch()

        self.refresh()

    def retranslate_ui(self):
        self.lbl_page_title.setText(t("financement_title"))
        self.lbl_info.setText(t("financement_info"))
        if hasattr(self, "lbl_score_hint"):
            self.lbl_score_hint.setText(t("financement_score_hint"))
        if hasattr(self, "grp_form"):
            self.grp_form.setTitle(t("financement_form_group"))
            self.btn_envoyer.setText(t("financement_send_btn"))
            self.f_articles.setPlaceholderText(t("financement_articles_ph"))
            self.f_motif.setPlaceholderText(t("financement_motif_ph"))
            self.grp_hist.setTitle(t("financement_hist_group"))
            self.table_hist.setHorizontalHeaderLabels(t("financement_hist_cols"))
            self._load_history()

    def _charger_fournisseurs(self):
        """Alimente le sélecteur avec les fournisseurs (banques/IMF/coopératives)
        de type 'commercants' actifs, pour que le commerçant choisisse à qui
        adresser sa demande de financement."""
        fournisseur_id_actuel = self.f_fournisseur.currentData()
        self.f_fournisseur.clear()
        try:
            fournisseurs = db.get_fournisseurs_commercants()
        except Exception as e:
            logging.getLogger(__name__).warning(f"Chargement fournisseurs commerçants échoué: {e}")
            fournisseurs = []
        if not fournisseurs:
            self.f_fournisseur.addItem(t("financement_fournisseur_aucun"), None)
            self.f_fournisseur.setEnabled(False)
            return
        self.f_fournisseur.setEnabled(True)
        self.f_fournisseur.addItem(t("financement_fournisseur_placeholder"), None)
        for f in fournisseurs:
            self.f_fournisseur.addItem(f["nom_institution"], f["id"])
        if fournisseur_id_actuel:
            idx = self.f_fournisseur.findData(fournisseur_id_actuel)
            if idx >= 0:
                self.f_fournisseur.setCurrentIndex(idx)

    def _envoyer(self):
        montant = self.f_montant.value()
        articles = self.f_articles.toPlainText().strip()
        motif = self.f_motif.toPlainText().strip()
        fournisseur_id = self.f_fournisseur.currentData()
        if not fournisseur_id:
            QMessageBox.warning(self, "Erreur", t("financement_fournisseur_required_error"))
            return
        if not montant or not articles:
            QMessageBox.warning(self, "Erreur", t("financement_empty_error"))
            return
        latest_score = db.get_latest_score(self.client["id"])
        score_id = latest_score.get("id") if latest_score else None
        db.create_demande_financement(
            client_id=self.client["id"], montant_demande=montant,
            duree_mois=self.f_duree.value(), motif=motif or None,
            articles_a_financer=articles, score_id=score_id,
            partenaire_id=fournisseur_id, type_demande="financement_stock")
        QMessageBox.information(self, "Envoyé", t("financement_sent_ok"))
        self.f_montant.setValue(0)
        self.f_articles.clear()
        self.f_motif.clear()
        self._load_history()

    def _statut_label(self, statut: str) -> str:
        return {
            "en_attente": t("financement_statut_attente"),
            "approuvé": t("financement_statut_approuve"),
            "rejeté": t("financement_statut_rejete"),
        }.get(statut, statut or "—")

    def _load_history(self):
        if not self.client:
            return
        demandes = [d for d in db.get_demandes_credit_by_client(self.client["id"])
                    if d.get("type_demande") == "financement_stock"]
        self.table_hist.setRowCount(0)
        for d in demandes:
            r = self.table_hist.rowCount()
            self.table_hist.insertRow(r)
            self.table_hist.setItem(r, 0, QTableWidgetItem((d.get("created_at") or "")[:16]))
            self.table_hist.setItem(r, 1, QTableWidgetItem(d.get("fournisseur_choisi") or "—"))
            item_m = QTableWidgetItem(f"{d.get('montant_demande', 0):,.0f}")
            item_m.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table_hist.setItem(r, 2, item_m)
            self.table_hist.setItem(r, 3, QTableWidgetItem(d.get("articles_a_financer") or "—"))
            statut = d.get("statut", "en_attente")
            item_s = QTableWidgetItem(self._statut_label(statut))
            color = {"en_attente": COLORS["warning"], "approuvé": COLORS["accent"],
                     "rejeté": COLORS["danger"]}.get(statut, COLORS["text_muted"])
            item_s.setForeground(QColor(color))
            self.table_hist.setItem(r, 4, item_s)
            self.table_hist.setItem(r, 5, QTableWidgetItem(d.get("commentaire") or "—"))

    def refresh(self):
        if hasattr(self, "f_fournisseur"):
            self._charger_fournisseurs()
        self._load_history()


class CommercantWindow(ClientUserWindow):
    """Espace dédié au commerçant/vendeur (role='commercant') : reprend
    l'espace client (score basé sur l'historique dépôt/retrait, transactions,
    messages, rapport) et y ajoute un onglet 'Financement' pour demander
    l'élargissement de son stock d'articles auprès des banques partenaires."""
    def __init__(self, user_session: dict):
        self.commercant = db.get_commercant_by_user_id(user_session["id"])
        super().__init__(user_session)
        suffix = t("commercant_sidebar_title")
        self.setWindowTitle(f"{APP_NAME} — {suffix}")

    def _nav_items(self):
        # Ordre du menu commerçant (demande explicite : transactions, score,
        # financement, demande de rapport, messages reçus, puis mon rapport).
        return [
            ("💳", t("nav_transactions"), "transactions"),
            ("📊", t("nav_score"), "score"),
            ("💰", t("nav_financement"), "financement"),
            ("✉️", t("nav_message"), "message"),
            ("📥", t("nav_inbox"), "inbox"),
            ("📄", t("nav_rapport"), "rapport"),
        ]

    def _build_pages(self):
        # Ne réutilise pas ClientUserWindow._build_pages() ici : l'ordre
        # d'ajout au QStackedWidget doit correspondre à l'ordre du menu
        # ci-dessus (voir _page_index_map), donc toutes les pages du
        # commerçant sont construites et empilées ensemble, dans cet ordre.
        self.page_transactions = ClientTransactionsPage(self.user_session, self.client)
        self.page_score = ClientScorePage(self.user_session, self.client)
        self.page_financement = ClientFinancementPage(self.user_session, self.client)
        self.page_message = ClientMessagePage(self.user_session, self.client)
        self.page_inbox = ClientInboxPage(self.user_session, self.client)
        self.page_rapport = ClientRapportPage(self.user_session, self.client)

        self.stack.addWidget(self.page_transactions)
        self.stack.addWidget(self.page_score)
        self.stack.addWidget(self.page_financement)
        self.stack.addWidget(self.page_message)
        self.stack.addWidget(self.page_inbox)
        self.stack.addWidget(self.page_rapport)

    def _page_index_map(self):
        return {
            "transactions": 0,
            "score": 1,
            "financement": 2,
            "message": 3,
            "inbox": 4,
            "rapport": 5,
        }

    def _refreshable_pages(self):
        return {
            "transactions": self.page_transactions,
            "score": self.page_score,
            "financement": self.page_financement,
            "inbox": self.page_inbox,
            "rapport": self.page_rapport,
        }

    def _setup_ui(self):
        super()._setup_ui()
        if self.commercant:
            self._inject_business_banner()

    def _refresh_language(self):
        super()._refresh_language()
        self.setWindowTitle(f"{APP_NAME} — {t('commercant_sidebar_title')}")

    def _inject_business_banner(self):
        """Ajoute un bandeau d'informations sur le commerce en haut de la
        page 'Mon Score', pour rappeler le contexte de la demande de
        financement (secteur, articles vendus, objectif)."""
        try:
            banner = QGroupBox(t("commercant_info_card_title"))
            grid = QFormLayout(banner)
            grid.addRow(t("commercant_info_secteur") + ":",
                        QLabel(self.commercant.get("secteur_activite") or "—"))
            grid.addRow(t("commercant_info_articles") + ":",
                        QLabel(self.commercant.get("type_articles") or "—"))
            stock = self.commercant.get("montant_stock_estime") or 0
            grid.addRow(t("commercant_info_stock") + ":", QLabel(f"{stock:,.0f} FCFA"))
            objectif = self.commercant.get("objectif_financement") or "—"
            lbl_objectif = QLabel(objectif)
            lbl_objectif.setWordWrap(True)
            grid.addRow(t("commercant_info_objectif") + ":", lbl_objectif)
            layout = self.page_score.layout()
            if layout is not None:
                layout.insertWidget(1, banner)
        except Exception:
            logging.getLogger(__name__).warning("Impossible d'insérer le bandeau commerçant.", exc_info=True)


# =============================================================================
# ══════════════════════  INTERFACE PARTENAIRE  ════════════════════════════════
# =============================================================================

class PartenaireWindow(QMainWindow):
    def __init__(self, user_session: dict):
        super().__init__()
        self.user_session = user_session
        self.partenaire = user_session.get("partenaire_info") or \
                          db.get_partenaire_by_user_id(user_session["id"])
        self.setWindowTitle(f"{APP_NAME} — Espace Partenaire: {self.partenaire['nom_institution'] if self.partenaire else '—'}")
        self.setMinimumSize(800, 550)
        self.resize(1100, 700)
        self._setup_ui()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setMinimumWidth(170)
        sidebar.setMaximumWidth(250)
        sidebar.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        sidebar.setStyleSheet(f"QFrame {{ background-color: {COLORS['bg_card']}; border-right: 1px solid {COLORS['border']}; }}")
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(10, 15, 10, 15)
        sb_layout.setSpacing(5)

        lbl_logo = QLabel("🏦")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 30pt;")
        sb_layout.addWidget(lbl_logo)

        nom_inst = self.partenaire["nom_institution"] if self.partenaire else "Partenaire"
        lbl_app = QLabel(nom_inst)
        lbl_app.setAlignment(Qt.AlignCenter)
        lbl_app.setWordWrap(True)
        lbl_app.setStyleSheet(f"color: {COLORS['secondary']}; font-weight: bold; font-size: 9pt;")
        sb_layout.addWidget(lbl_app)

        sep = QFrame(); sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"color: {COLORS['border']};")
        sb_layout.addWidget(sep)

        nav_items = [
            ("📄", t("part_nav_rapports"), "rapports"),
            ("👥", t("part_nav_clients"), "clients"),
            ("🛍️", t("part_nav_financement"), "financement"),
            ("🔔", t("part_nav_notifications"), "notifications"),
        ]
        self.nav_buttons = {}
        for icon, label, key in nav_items:
            btn = QPushButton(f"  {icon}  {label}")
            btn.setCheckable(True)
            btn.setFixedHeight(40)
            btn.setStyleSheet(f"""
                QPushButton {{ background-color: transparent; color: {COLORS['text_muted']};
                    border: none; border-radius: 6px; text-align: left; padding-left: 10px; font-size: 10pt; }}
                QPushButton:hover {{ background-color: {COLORS['bg_input']}; color: {COLORS['text_light']}; }}
                QPushButton:checked {{ background-color: {COLORS['primary']}; color: white; font-weight: bold; }}
            """)
            btn.clicked.connect(lambda checked, k=key: self._navigate(k))
            sb_layout.addWidget(btn)
            self.nav_buttons[key] = btn

        sb_layout.addStretch()

        # Badge notifications
        self.lbl_notif_badge = QLabel()
        self.lbl_notif_badge.setAlignment(Qt.AlignCenter)
        self.lbl_notif_badge.setStyleSheet(f"color: {COLORS['danger']}; font-size: 9pt;")
        sb_layout.addWidget(self.lbl_notif_badge)

        lbl_user = QLabel(f"👤 {self.user_session['full_name']}")
        lbl_user.setWordWrap(True)
        lbl_user.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt; padding: 5px;")
        sb_layout.addWidget(lbl_user)

        self.btn_logout_part = QPushButton(t("part_logout"))
        self.btn_logout_part.setObjectName("btn_flat")
        self.btn_logout_part.clicked.connect(self._logout)
        sb_layout.addWidget(self.btn_logout_part)

        main_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.stack.setContentsMargins(15, 15, 15, 15)
        main_layout.addWidget(self.stack)

        self.page_rapports = PartenaireRapportsPage(self.partenaire)
        self.page_clients = PartenaireClientsPage(self.user_session, self.partenaire)
        self.page_financement = PartenaireFinancementPage(self.user_session, self.partenaire)
        self.page_notifs = PartenaireNotificationsPage(self.partenaire)

        self.stack.addWidget(self.page_rapports)
        self.stack.addWidget(self.page_clients)
        self.stack.addWidget(self.page_financement)
        self.stack.addWidget(self.page_notifs)

        self._navigate("rapports")
        self._update_notif_badge()

    def _navigate(self, key):
        pages = {"rapports": 0, "clients": 1, "financement": 2, "notifications": 3}
        self.stack.setCurrentIndex(pages.get(key, 0))
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == key)
        if key == "rapports":
            self.page_rapports.refresh()
        elif key == "clients":
            self.page_clients.refresh()
        elif key == "financement":
            self.page_financement.refresh()
        elif key == "notifications":
            self.page_notifs.refresh()
            self._update_notif_badge()

    def _update_notif_badge(self):
        if self.partenaire:
            n = db.count_unread_notifications(self.partenaire["id"])
            self.lbl_notif_badge.setText(t("part_notif_badge", n) if n else "")

    def _refresh_language(self):
        """Met à jour tous les textes de la fenêtre partenaire selon la langue courante."""
        nav_labels = {
            "rapports": ("📄", t("part_nav_rapports")),
            "clients": ("👥", t("part_nav_clients")),
            "financement": ("🛍️", t("part_nav_financement")),
            "notifications": ("🔔", t("part_nav_notifications")),
        }
        for key, (icon, label) in nav_labels.items():
            if key in self.nav_buttons:
                self.nav_buttons[key].setText(f"  {icon}  {label}")
        if hasattr(self, 'btn_logout_part'):
            self.btn_logout_part.setText(t("part_logout"))
        self._update_notif_badge()
        for page in [self.page_rapports, self.page_clients, self.page_financement, self.page_notifs]:
            if hasattr(page, 'retranslate_ui'):
                page.retranslate_ui()

    def _logout(self):
        db.invalidate_session(self.user_session.get("token"))
        db.log_audit(self.user_session["id"], "LOGOUT")
        self.close()
        home = HomeWindow()
        home.setStyleSheet(get_stylesheet())
        home.login_success.connect(_on_login_success)
        if home.exec_() != QDialog.Accepted:
            QApplication.quit()


class PartenaireFinancementPage(QWidget):
    """Espace Partenaire : instruction des demandes de financement soumises
    par les commerçants pour élargir leurs articles (stock de marchandises),
    sur la base de l'historique de leurs transactions (dépôts/retraits)."""
    def __init__(self, user_session, partenaire, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.partenaire = partenaire
        self._demandes = []
        self._selected = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.lbl_title = QLabel(t("part_financement_title"))
        self.lbl_title.setObjectName("section_title")
        layout.addWidget(self.lbl_title)

        self.lbl_info = QLabel(t("part_financement_info"))
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setStyleSheet(f"color: {COLORS['text_muted']};")
        layout.addWidget(self.lbl_info)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(t("part_financement_cols"))
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.clicked.connect(self._on_row_clicked)
        layout.addWidget(self.table)

        self.grp_detail = QGroupBox(t("part_financement_detail_group"))
        detail_layout = QVBoxLayout(self.grp_detail)

        self.lbl_detail = QLabel(t("part_financement_click_hint"))
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setStyleSheet(
            f"color: {COLORS['text_muted']}; padding: 10px; "
            f"background-color: {COLORS['bg_input']}; border-radius: 6px;")
        self.lbl_detail.setMinimumHeight(90)
        detail_layout.addWidget(self.lbl_detail)

        self.txt_commentaire = QLineEdit()
        self.txt_commentaire.setPlaceholderText(t("part_financement_comment_ph"))
        detail_layout.addWidget(self.txt_commentaire)

        btns = QHBoxLayout()
        self.btn_approve = QPushButton(t("part_financement_approve_btn"))
        self.btn_approve.setObjectName("btn_secondary")
        self.btn_approve.clicked.connect(lambda: self._decider("approuvé"))
        btns.addWidget(self.btn_approve)
        self.btn_reject = QPushButton(t("part_financement_reject_btn"))
        self.btn_reject.clicked.connect(lambda: self._decider("rejeté"))
        btns.addWidget(self.btn_reject)
        detail_layout.addLayout(btns)

        layout.addWidget(self.grp_detail)

        self.refresh()

    def retranslate_ui(self):
        self.lbl_title.setText(t("part_financement_title"))
        self.lbl_info.setText(t("part_financement_info"))
        self.table.setHorizontalHeaderLabels(t("part_financement_cols"))
        self.grp_detail.setTitle(t("part_financement_detail_group"))
        self.txt_commentaire.setPlaceholderText(t("part_financement_comment_ph"))
        self.btn_approve.setText(t("part_financement_approve_btn"))
        self.btn_reject.setText(t("part_financement_reject_btn"))
        if not self._selected:
            self.lbl_detail.setText(t("part_financement_click_hint"))

    def _statut_label(self, statut: str) -> str:
        return {
            "en_attente": t("financement_statut_attente"),
            "approuvé": t("financement_statut_approuve"),
            "rejeté": t("financement_statut_rejete"),
        }.get(statut, statut or "—")

    def refresh(self):
        partenaire_id = self.partenaire.get("id") if self.partenaire else None
        self._demandes = db.get_demandes_financement(
            type_demande="financement_stock", partenaire_id=partenaire_id)
        self.table.setRowCount(0)
        for d in self._demandes:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem((d.get("created_at") or "")[:16]))
            nom_commercant = d.get("nom_commerce") or f"{d.get('prenom','')} {d.get('nom','')}".strip()
            self.table.setItem(r, 1, QTableWidgetItem(nom_commercant or "—"))
            self.table.setItem(r, 2, QTableWidgetItem(d.get("secteur_activite") or "—"))
            self.table.setItem(r, 3, QTableWidgetItem(d.get("articles_a_financer") or "—"))
            item_m = QTableWidgetItem(f"{d.get('montant_demande', 0):,.0f}")
            item_m.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 4, item_m)
            self.table.setItem(r, 5, QTableWidgetItem(str(d.get("score_actuel", "—"))))
            statut = d.get("statut", "en_attente")
            item_s = QTableWidgetItem(self._statut_label(statut))
            color = {"en_attente": COLORS["warning"], "approuvé": COLORS["accent"],
                     "rejeté": COLORS["danger"]}.get(statut, COLORS["text_muted"])
            item_s.setForeground(QColor(color))
            self.table.setItem(r, 6, item_s)
            self.table.item(r, 0).setData(Qt.UserRole, d)

    def _on_row_clicked(self, index):
        item = self.table.item(index.row(), 0)
        if not item:
            return
        d = item.data(Qt.UserRole)
        if not d:
            return
        self._selected = d
        nom_commercant = d.get("nom_commerce") or f"{d.get('prenom','')} {d.get('nom','')}".strip()
        self.lbl_detail.setStyleSheet(
            f"color: {COLORS['text_light']}; padding: 10px; "
            f"background-color: {COLORS['bg_input']}; border-radius: 6px;")
        self.lbl_detail.setText(
            f"🛍️ {nom_commercant}  ({d.get('client_code','—')})\n"
            f"Secteur : {d.get('secteur_activite') or '—'}   |   "
            f"Score : {d.get('score_actuel', '—')} / 1000\n"
            f"Montant demandé : {d.get('montant_demande', 0):,.0f} FCFA sur "
            f"{d.get('duree_mois', '—')} mois\n"
            f"Articles / stock à financer : {d.get('articles_a_financer') or '—'}\n"
            f"Motif : {d.get('motif') or '—'}\n"
            f"Statut actuel : {self._statut_label(d.get('statut'))}")
        self.txt_commentaire.setText(d.get("commentaire") or "")

    def _decider(self, statut: str):
        if not self._selected:
            QMessageBox.warning(self, "Erreur", t("part_financement_none_selected"))
            return
        if self._selected.get("statut") not in (None, "en_attente"):
            QMessageBox.information(self, "Info", t("part_financement_already_decided"))
            return
        commentaire = self.txt_commentaire.text().strip() or None
        db.decision_demande_financement(
            demande_id=self._selected["id"], statut=statut,
            decision_par=self.user_session["id"], commentaire=commentaire)
        QMessageBox.information(self, "OK", t("part_financement_decision_ok"))
        self._selected = None
        self.lbl_detail.setText(t("part_financement_click_hint"))
        self.txt_commentaire.clear()
        self.refresh()


class PartenaireRapportsPage(QWidget):
    def __init__(self, partenaire, parent=None):
        super().__init__(parent)
        self.partenaire = partenaire
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.lbl_title = QLabel(t("part_rapports_title"))
        self.lbl_title.setObjectName("section_title")
        layout.addWidget(self.lbl_title)

        self.lbl_info = QLabel(t("part_rapports_info"))
        self.lbl_info.setStyleSheet(f"color: {COLORS['text_muted']};")
        layout.addWidget(self.lbl_info)

        # Barre de recherche
        search_bar = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText(t("part_rapports_search_ph"))
        self.txt_search.setFixedWidth(400)
        self.txt_search.textChanged.connect(self._filter)
        search_bar.addWidget(self.txt_search)
        search_bar.addStretch()
        btn_refresh = QPushButton("🔄")
        btn_refresh.setObjectName("btn_flat")
        btn_refresh.setFixedWidth(36)
        btn_refresh.clicked.connect(self.refresh)
        search_bar.addWidget(btn_refresh)
        layout.addLayout(search_bar)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(t("part_rapports_cols"))
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table)

        self.lbl_count = QLabel("")
        self.lbl_count.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(self.lbl_count)

        self._all_rapports = []
        self.refresh()

    def retranslate_ui(self):
        if hasattr(self, 'lbl_title'):
            self.lbl_title.setText(t("part_rapports_title"))
        if hasattr(self, 'lbl_info'):
            self.lbl_info.setText(t("part_rapports_info"))
        if hasattr(self, 'txt_search'):
            self.txt_search.setPlaceholderText(t("part_rapports_search_ph"))
        if hasattr(self, 'table'):
            self.table.setHorizontalHeaderLabels(t("part_rapports_cols"))
        self._display(self._all_rapports)

    def refresh(self):
        self._all_rapports = db.get_all_rapports()
        self._display(self._all_rapports)

    def _filter(self, text):
        if not text:
            self._display(self._all_rapports)
            return
        text = text.lower()
        filtered = [r for r in self._all_rapports if
                    text in str(r.get("id", "")).lower() or
                    text in (r.get("client_code") or "").lower() or
                    text in (r.get("nom") or "").lower() or
                    text in (r.get("prenom") or "").lower()]
        self._display(filtered)

    def _display(self, rapports):
        self.table.setRowCount(0)
        for rap in rapports:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(rap["id"])))
            self.table.setItem(r, 1, QTableWidgetItem(rap.get("client_code", "—")))
            nom = f"{rap.get('prenom', '')} {rap.get('nom', '')}"
            self.table.setItem(r, 2, QTableWidgetItem(nom))

            score = rap.get("score", 0)
            item_s = QTableWidgetItem(str(score))
            item_s.setTextAlignment(Qt.AlignCenter)
            color = next((col for cat, (lo, hi, col) in SCORE_CATEGORIES.items()
                           if lo <= score <= hi), COLORS["text_muted"])
            item_s.setForeground(QColor(color))
            self.table.setItem(r, 3, item_s)

            self.table.setItem(r, 4, QTableWidgetItem(rap.get("categorie", "—")))
            plafond = rap.get("plafond_credit", 0) or 0
            self.table.setItem(r, 5, QTableWidgetItem(f"{plafond:,.0f}"))
            self.table.setItem(r, 6, QTableWidgetItem((rap.get("calcule_le") or "")[:10]))

            btn_dl = QPushButton(t("part_rapports_open_btn"))
            btn_dl.setFixedHeight(28)
            btn_dl.setObjectName("btn_flat")
            rapport_path = rap.get("rapport_path")
            if rapport_path and os.path.exists(rapport_path):
                btn_dl.clicked.connect(lambda _, p=rapport_path: self._ouvrir_rapport(p))
            else:
                btn_dl.setText(t("part_rapports_unavailable"))
                btn_dl.setEnabled(False)
            self.table.setCellWidget(r, 7, btn_dl)

        self.lbl_count.setText(t("part_rapports_count", len(rapports)))

    def _ouvrir_rapport(self, path):
        import subprocess
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.run(["open", path])
            else:
                subprocess.run(["xdg-open", path])
        except Exception as e:
            QMessageBox.warning(self, "Erreur", f"Impossible d'ouvrir le fichier:\n{e}")


class PartenaireClientsPage(QWidget):
    def __init__(self, user_session, partenaire, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.partenaire = partenaire
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # Toolbar
        toolbar = QHBoxLayout()
        self.lbl_clients_title = QLabel(t("part_clients_title"))
        self.lbl_clients_title.setObjectName("section_title")
        toolbar.addWidget(self.lbl_clients_title)
        toolbar.addStretch()
        self.btn_add_client = QPushButton(t("part_clients_add_btn"))
        self.btn_add_client.setObjectName("btn_secondary")
        self.btn_add_client.clicked.connect(self._add_client)
        toolbar.addWidget(self.btn_add_client)
        layout.addLayout(toolbar)

        # Table clients partenaire
        self.table_clients = QTableWidget(0, 8)
        cols_part = list(t("part_clients_cols")) + ["Date Remboursement"]
        self.table_clients.setHorizontalHeaderLabels(cols_part)
        self.table_clients.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_clients.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table_clients.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table_clients.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_clients.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_clients.clicked.connect(self._on_client_clicked)
        layout.addWidget(self.table_clients)

        # Détail historique client sélectionné
        self.grp_hist = QGroupBox(t("part_clients_hist_group"))
        hist_layout = QVBoxLayout(self.grp_hist)

        self.lbl_client_sel = QLabel(t("part_clients_hist_hint"))
        self.lbl_client_sel.setStyleSheet(f"color: {COLORS['text_muted']};")
        hist_layout.addWidget(self.lbl_client_sel)

        self.tabs_hist = QTabWidget()
        self.tab_avant = QWidget()
        self.tab_apres = QWidget()

        self._build_tx_table(self.tab_avant, "avant")
        self._build_tx_table(self.tab_apres, "apres")

        self.tabs_hist.addTab(self.tab_avant, t("part_clients_tab_avant"))
        self.tabs_hist.addTab(self.tab_apres, t("part_clients_tab_apres"))
        hist_layout.addWidget(self.tabs_hist)
        layout.addWidget(self.grp_hist)

        self._selected_client_data = None
        self.refresh()

    def retranslate_ui(self):
        if hasattr(self, 'lbl_clients_title'):
            self.lbl_clients_title.setText(t("part_clients_title"))
        if hasattr(self, 'btn_add_client'):
            self.btn_add_client.setText(t("part_clients_add_btn"))
        if hasattr(self, 'table_clients'):
            self.table_clients.setHorizontalHeaderLabels(t("part_clients_cols"))
        if hasattr(self, 'grp_hist'):
            self.grp_hist.setTitle(t("part_clients_hist_group"))
        if hasattr(self, 'lbl_client_sel') and not self._selected_client_data:
            self.lbl_client_sel.setText(t("part_clients_hist_hint"))
        if hasattr(self, 'tabs_hist'):
            self.tabs_hist.setTabText(0, t("part_clients_tab_avant"))
            self.tabs_hist.setTabText(1, t("part_clients_tab_apres"))
        if hasattr(self, 'table_tx_avant'):
            self.table_tx_avant.setHorizontalHeaderLabels(t("part_clients_tx_cols"))
        if hasattr(self, 'table_tx_apres'):
            self.table_tx_apres.setHorizontalHeaderLabels(t("part_clients_tx_cols"))

    def _build_tx_table(self, tab, name):
        layout = QVBoxLayout(tab)
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(t("part_clients_tx_cols"))
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setMaximumHeight(200)
        layout.addWidget(table)
        setattr(self, f"table_tx_{name}", table)

    def refresh(self):
        if not self.partenaire:
            return
        clients = db.get_clients_partenaire(self.partenaire["id"])
        self.table_clients.setRowCount(0)
        for cl in clients:
            r = self.table_clients.rowCount()
            self.table_clients.insertRow(r)
            self.table_clients.setItem(r, 0, QTableWidgetItem(cl.get("client_code", "—")))
            nom = f"{cl.get('prenom', '')} {cl.get('nom', '')}"
            self.table_clients.setItem(r, 1, QTableWidgetItem(nom))
            self.table_clients.setItem(r, 2, QTableWidgetItem(cl.get("telephone", "—")))
            montant = cl.get("montant_pret", 0) or 0
            self.table_clients.setItem(r, 3, QTableWidgetItem(f"{montant:,.0f}"))
            self.table_clients.setItem(r, 4, QTableWidgetItem((cl.get("date_pret") or "")[:10]))
            score = cl.get("score_actuel", 0)
            item_s = QTableWidgetItem(str(score) if score else "—")
            item_s.setTextAlignment(Qt.AlignCenter)
            self.table_clients.setItem(r, 5, item_s)
            self.table_clients.setItem(r, 6, QTableWidgetItem(cl.get("statut_pret", "—")))
            date_remb = (cl.get("date_remboursement") or "")[:10]
            item_remb = QTableWidgetItem(date_remb if date_remb else "—")
            item_remb.setTextAlignment(Qt.AlignCenter)
            if date_remb:
                item_remb.setForeground(QColor(COLORS["warning"]))
            self.table_clients.setItem(r, 7, item_remb)
            self.table_clients.item(r, 0).setData(Qt.UserRole, cl)

    def _on_client_clicked(self, index):
        row = index.row()
        item = self.table_clients.item(row, 0)
        if item:
            cl_data = item.data(Qt.UserRole)
            if cl_data:
                self._selected_client_data = cl_data
                self._load_historique(cl_data)

    def _load_historique(self, cl_data):
        client_id = cl_data.get("client_id") or cl_data.get("id")
        date_pret = cl_data.get("date_pret") or datetime.now().isoformat()
        nom = f"{cl_data.get('prenom', '')} {cl_data.get('nom', '')}"
        self.lbl_client_sel.setText(f"Historique de: {nom} — Prêt du {date_pret[:10]}")

        avant, apres = db.get_client_transactions_split(client_id, date_pret)
        self._fill_tx_table(self.table_tx_avant, avant)
        self._fill_tx_table(self.table_tx_apres, apres)

        self.tabs_hist.setTabText(0, f"{t('part_clients_tab_avant')} ({len(avant)})")
        self.tabs_hist.setTabText(1, f"{t('part_clients_tab_apres')} ({len(apres)})")

    def _fill_tx_table(self, table, transactions):
        table.setRowCount(0)
        for tx in transactions:
            r = table.rowCount()
            table.insertRow(r)
            table.setItem(r, 0, QTableWidgetItem(tx["date_transaction"][:16]))
            table.setItem(r, 1, QTableWidgetItem(tx["type_transaction"]))
            item_m = QTableWidgetItem(f"{tx['montant']:,.0f}")
            item_m.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if tx["type_transaction"] in ["Dépôt", "Transfert reçu"]:
                item_m.setForeground(QColor(COLORS["accent"]))
            else:
                item_m.setForeground(QColor(COLORS["danger"]))
            table.setItem(r, 2, item_m)
            solde = f"{tx['solde_apres']:,.0f}" if tx.get("solde_apres") else "—"
            table.setItem(r, 3, QTableWidgetItem(solde))
            table.setItem(r, 4, QTableWidgetItem(tx.get("operateur", "—")))

    def _add_client(self):
        if not self.partenaire:
            return
        dlg = AjouterClientPartenaireDialog(self.partenaire["id"], self)
        if dlg.exec_() == QDialog.Accepted:
            self.refresh()


class AjouterClientPartenaireDialog(QDialog):
    def __init__(self, partenaire_id, parent=None):
        super().__init__(parent)
        self.partenaire_id = partenaire_id
        self.setWindowTitle("Ajouter un Client Emprunteur")
        self.setMinimumWidth(420)
        self.resize(480, 600)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        lbl = QLabel("Rechercher le client dans la base de données:")
        lbl.setStyleSheet(f"color: {COLORS['text_muted']};")
        layout.addWidget(lbl)

        # Recherche client
        search_bar = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Nom, téléphone ou code client...")
        self.txt_search.textChanged.connect(self._search)
        btn_search = QPushButton("🔍")
        btn_search.setObjectName("btn_flat")
        btn_search.clicked.connect(lambda: self._search(self.txt_search.text()))
        search_bar.addWidget(self.txt_search)
        search_bar.addWidget(btn_search)
        layout.addLayout(search_bar)

        self.list_clients = QListWidget()
        self.list_clients.setMaximumHeight(150)
        layout.addWidget(self.list_clients)

        # Informations prêt
        grp_pret = QGroupBox("Informations du Prêt")
        form = QFormLayout(grp_pret)
        self.f_montant = QLineEdit()
        self.f_montant.setPlaceholderText("Montant en FCFA")
        self.f_date = QDateEdit(QDate.currentDate())
        self.f_date.setCalendarPopup(True)
        self.f_notes = QLineEdit()
        self.f_notes.setPlaceholderText("Notes optionnelles...")
        self.f_date_remboursement = QDateEdit(QDate.currentDate().addMonths(6))
        self.f_date_remboursement.setCalendarPopup(True)
        self.f_date_remboursement.setDisplayFormat("dd/MM/yyyy")
        form.addRow("Montant Prêt (FCFA):", self.f_montant)
        form.addRow("Date du Prêt:", self.f_date)
        form.addRow("Date de Remboursement:", self.f_date_remboursement)
        form.addRow("Notes:", self.f_notes)
        layout.addWidget(grp_pret)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler"); btn_cancel.setObjectName("btn_flat")
        btn_save = QPushButton("💾  Ajouter"); btn_save.setObjectName("btn_success")
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._save)
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_save)
        layout.addLayout(btn_bar)

        self._search("")

    def _search(self, text=""):
        clients = db.get_all_clients(text)
        self.list_clients.clear()
        for cl in clients:
            item = QListWidgetItem(
                f"{cl['prenom']} {cl['nom']} | {cl['telephone']} | {cl['client_code']}")
            item.setData(Qt.UserRole, cl["id"])
            self.list_clients.addItem(item)

    def _save(self):
        item = self.list_clients.currentItem()
        if not item:
            QMessageBox.warning(self, "Erreur", "Sélectionnez un client.")
            return
        client_id = item.data(Qt.UserRole)
        try:
            montant = float(self.f_montant.text().replace(" ", "").replace(",", "") or "0")
        except ValueError:
            QMessageBox.warning(self, "Erreur", "Montant invalide.")
            return
        date_pret = self.f_date.date().toString("yyyy-MM-dd")
        date_remboursement = self.f_date_remboursement.date().toString("yyyy-MM-dd")
        notes = self.f_notes.text().strip()
        db.add_client_partenaire(self.partenaire_id, client_id, montant, date_pret, notes, date_remboursement)
        QMessageBox.information(self, "Succès", "✅ Client ajouté à votre portefeuille!")
        self.accept()


class PartenaireNotificationsPage(QWidget):
    def __init__(self, partenaire, parent=None):
        super().__init__(parent)
        self.partenaire = partenaire
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.lbl_notif_title = QLabel(t("part_notif_title"))
        self.lbl_notif_title.setObjectName("section_title")
        layout.addWidget(self.lbl_notif_title)

        self.lbl_notif_info = QLabel(t("part_notif_info"))
        self.lbl_notif_info.setStyleSheet(f"color: {COLORS['text_muted']};")
        layout.addWidget(self.lbl_notif_info)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(t("part_notif_cols"))
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.clicked.connect(self._marquer_lue)
        layout.addWidget(self.table)

        self.lbl_count = QLabel("")
        self.lbl_count.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(self.lbl_count)
        self.refresh()

    def retranslate_ui(self):
        if hasattr(self, 'lbl_notif_title'):
            self.lbl_notif_title.setText(t("part_notif_title"))
        if hasattr(self, 'lbl_notif_info'):
            self.lbl_notif_info.setText(t("part_notif_info"))
        if hasattr(self, 'table'):
            self.table.setHorizontalHeaderLabels(t("part_notif_cols"))
        self.refresh()

    def refresh(self):
        if not self.partenaire:
            return
        notifs = db.get_notifications_partenaire(self.partenaire["id"])
        self.table.setRowCount(0)
        non_lus = 0
        for n in notifs:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem((n.get("created_at") or "")[:16]))
            nom = f"{n.get('client_prenom', '')} {n.get('client_nom', '')}"
            self.table.setItem(r, 1, QTableWidgetItem(nom))

            type_alerte = n.get("type_alerte", "info")
            color_map = {"info": COLORS["info"], "alerte": COLORS["warning"], "urgent": COLORS["danger"]}
            item_type = QTableWidgetItem(f"{'⚠️' if type_alerte=='alerte' else '🚨' if type_alerte=='urgent' else 'ℹ️'} {type_alerte.upper()}")
            item_type.setForeground(QColor(color_map.get(type_alerte, COLORS["info"])))
            self.table.setItem(r, 2, item_type)

            self.table.setItem(r, 3, QTableWidgetItem(n.get("titre", "—")))
            self.table.setItem(r, 4, QTableWidgetItem(n.get("contenu", "—")))

            lu = n.get("lu", 0)
            item_s = QTableWidgetItem(t("part_notif_read") if lu else t("part_notif_unread"))
            item_s.setForeground(QColor(COLORS["text_muted"] if lu else COLORS["accent"]))
            self.table.setItem(r, 5, item_s)

            if not lu:
                non_lus += 1
                for col in range(6):
                    if self.table.item(r, col):
                        self.table.item(r, col).setBackground(QColor(COLORS["primary"]).darker(180))

            self.table.item(r, 0).setData(Qt.UserRole, n["id"])

        self.lbl_count.setText(t("part_notif_count", non_lus, len(notifs)))

    def _marquer_lue(self, index):
        row = index.row()
        item = self.table.item(row, 0)
        if item:
            notif_id = item.data(Qt.UserRole)
            if notif_id:
                db.marquer_notification_lue(notif_id)
                self.refresh()


# =============================================================================
# ══════════════════════  INTERFACE ADMIN / AGENT  ════════════════════════════
# =============================================================================

# ─── Page Dashboard ───────────────────────────────────────────────────────────
class DashboardPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self.lbl_title = QLabel(t("dashboard_title"))
        self.lbl_title.setObjectName("section_title")
        layout.addWidget(self.lbl_title)

        self.cards_row = QHBoxLayout()
        self.card_clients = StatCard(t("stat_total_clients"), "0", t("stat_enregistres"), COLORS["primary"])
        self.card_scores = StatCard(t("stat_scores"), "0", t("stat_evaluations"), COLORS["secondary"])
        self.card_avg = StatCard(t("stat_avg"), "0", "/ 1000", COLORS["info"])
        self.card_partenaires = StatCard(t("stat_partenaires"), "0", t("stat_actifs"), COLORS["accent"])
        for c in [self.card_clients, self.card_scores, self.card_avg, self.card_partenaires]:
            self.cards_row.addWidget(c)
        layout.addLayout(self.cards_row)

        row2 = QHBoxLayout()
        self.card_credits = StatCard(t("stat_credits"), "0", t("stat_dossiers"), COLORS["secondary"])
        self.card_msgs = StatCard(t("stat_msgs"), "0", t("stat_non_lus"), COLORS["danger"])
        row2.addWidget(self.card_credits)
        row2.addWidget(self.card_msgs)
        row2.addStretch()
        layout.addLayout(row2)

        self.grp_recent = QGroupBox(t("recent_activity"))
        recent_layout = QVBoxLayout(self.grp_recent)
        self.table_recent = QTableWidget(0, 4)
        self.table_recent.setHorizontalHeaderLabels(["Client", "Score", "Catégorie", "Date"])
        self.table_recent.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_recent.setMaximumHeight(220)
        self.table_recent.setEditTriggers(QTableWidget.NoEditTriggers)
        recent_layout.addWidget(self.table_recent)
        layout.addWidget(self.grp_recent)

    def retranslate_ui(self):
        self.lbl_title.setText(t("dashboard_title"))
        self.card_clients.retranslate(t("stat_total_clients"), t("stat_enregistres"))
        self.card_scores.retranslate(t("stat_scores"), t("stat_evaluations"))
        self.card_avg.retranslate(t("stat_avg"), "/ 1000")
        self.card_partenaires.retranslate(t("stat_partenaires"), t("stat_actifs"))
        self.card_credits.retranslate(t("stat_credits"), t("stat_dossiers"))
        self.card_msgs.retranslate(t("stat_msgs"), t("stat_non_lus"))
        self.grp_recent.setTitle(t("recent_activity"))

    def refresh(self):
        stats = db.get_dashboard_stats()
        self.card_clients.update_value(stats["total_clients"])
        self.card_scores.update_value(stats["total_scores"])
        self.card_avg.update_value(stats["avg_score"])
        self.card_partenaires.update_value(stats.get("total_partenaires", 0))
        self.card_credits.update_value(stats["credits_approuves"])
        msgs = stats.get("messages_non_lus", 0)
        self.card_msgs.update_value(msgs)

        conn = db.get_connection()
        c = conn.cursor()
        c.execute("""
            SELECT cl.prenom||' '||cl.nom as nom, cs.score, cs.categorie,
                   strftime('%d/%m/%Y %H:%M', cs.calcule_le) as date
            FROM credit_scores cs JOIN clients cl ON cs.client_id = cl.id
            ORDER BY cs.calcule_le DESC LIMIT 10
        """)
        rows = c.fetchall()
        conn.close()

        self.table_recent.setRowCount(0)
        for row in rows:
            r = self.table_recent.rowCount()
            self.table_recent.insertRow(r)
            self.table_recent.setItem(r, 0, QTableWidgetItem(row[0]))
            item_s = QTableWidgetItem(str(row[1]))
            item_s.setTextAlignment(Qt.AlignCenter)
            color = next((col for cat, (lo, hi, col) in SCORE_CATEGORIES.items()
                          if cat == row[2]), COLORS["text_muted"])
            item_s.setForeground(QColor(color))
            self.table_recent.setItem(r, 1, item_s)
            self.table_recent.setItem(r, 2, QTableWidgetItem(row[2]))
            self.table_recent.setItem(r, 3, QTableWidgetItem(row[3] or "—"))


# ─── Page Partenaires (Admin) ─────────────────────────────────────────────────
class PartenairesAdminPage(QWidget):
    def __init__(self, user_session, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self._selected_client_id = None
        self._selected_partenaire_id = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        lbl = QLabel("🏦 Gestion des Partenaires")
        lbl.setObjectName("section_title")
        toolbar.addWidget(lbl)
        toolbar.addStretch()
        self.btn_add_part = QPushButton(t("partenaires_btn_add"))
        self.btn_add_part.setObjectName("btn_secondary")
        self.btn_add_part.clicked.connect(self._add_partenaire)
        toolbar.addWidget(self.btn_add_part)
        self.btn_delete_part = QPushButton(t("partenaires_btn_delete"))
        self.btn_delete_part.setObjectName("btn_danger")
        self.btn_delete_part.setEnabled(False)
        self.btn_delete_part.clicked.connect(self._delete_partenaire)
        toolbar.addWidget(self.btn_delete_part)
        layout.addLayout(toolbar)

        self.table_part = QTableWidget(0, 7)
        self.table_part.setHorizontalHeaderLabels([
            "Institution", "Type", "Département", "Username", "Email", "Statut", "Créé le"])
        self.table_part.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_part.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_part.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_part.clicked.connect(self._on_partenaire_clicked)
        self.table_part.itemSelectionChanged.connect(self._on_part_selection_changed)
        layout.addWidget(self.table_part)

        # Section: liste clients du partenaire sélectionné (lecture seule pour admin)
        # Le titre change dynamiquement avec le nom du partenaire sélectionné
        self.grp_clients = QGroupBox("👥 Clients du Partenaire Sélectionné (Lecture seule)")
        clients_layout = QVBoxLayout(self.grp_clients)
        self.lbl_part_sel = QLabel("Cliquez sur un partenaire pour voir ses clients emprunteurs.")
        self.lbl_part_sel.setStyleSheet(f"color: {COLORS['text_muted']};")
        clients_layout.addWidget(self.lbl_part_sel)
        self.table_part_clients = QTableWidget(0, 7)
        self.table_part_clients.setHorizontalHeaderLabels([
            "Code", "Nom Client", "Téléphone", "Montant Prêt (FCFA)", "Date Prêt", "Date Remboursement", "Score Actuel"])
        self.table_part_clients.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_part_clients.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_part_clients.setMaximumHeight(180)
        self.table_part_clients.itemSelectionChanged.connect(self._on_client_part_selection_changed)
        clients_layout.addWidget(self.table_part_clients)

        # ── Sous-section: date de remboursement (lecture seule, saisie par le partenaire) ──
        self.grp_remboursement = QGroupBox("📅 Date de Remboursement (saisie par le partenaire)")
        remb_layout = QFormLayout(self.grp_remboursement)
        remb_layout.setSpacing(8)

        self.lbl_client_sel_name = QLabel("—")
        self.lbl_client_sel_name.setStyleSheet(
            f"color: {COLORS['secondary']}; font-size: 11pt; font-weight: bold;")
        remb_layout.addRow("Client sélectionné :", self.lbl_client_sel_name)

        self.lbl_date_remb_value = QLabel("—")
        self.lbl_date_remb_value.setStyleSheet(
            f"color: {COLORS['warning']}; font-size: 11pt; font-weight: bold;")
        remb_layout.addRow("Date de remboursement :", self.lbl_date_remb_value)

        lbl_info_remb = QLabel("ℹ️ Cette date est saisie par le partenaire lors de l'ajout du client.")
        lbl_info_remb.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        remb_layout.addRow("", lbl_info_remb)

        clients_layout.addWidget(self.grp_remboursement)
        layout.addWidget(self.grp_clients)

        # Section Notifications
        grp_notif = QGroupBox("🔔 Envoyer une Notification à un Partenaire")
        notif_form = QFormLayout(grp_notif)

        self.combo_partenaire = QComboBox()
        self.combo_client_notif = QComboBox()
        self.f_titre_notif = QLineEdit()
        self.f_contenu_notif = QTextEdit()
        self.f_contenu_notif.setMaximumHeight(80)
        self.combo_alerte = QComboBox()
        self.combo_alerte.addItems(["info", "alerte", "urgent"])

        notif_form.addRow("Partenaire:", self.combo_partenaire)
        notif_form.addRow("Client concerné:", self.combo_client_notif)
        notif_form.addRow("Type d'alerte:", self.combo_alerte)
        notif_form.addRow("Titre:", self.f_titre_notif)
        notif_form.addRow("Message:", self.f_contenu_notif)

        btn_notif = QPushButton("📤 Envoyer la Notification")
        btn_notif.setObjectName("btn_secondary")
        btn_notif.clicked.connect(self._envoyer_notification)
        notif_form.addRow("", btn_notif)
        layout.addWidget(grp_notif)

        self.refresh()

    def refresh(self):
        partenaires = db.get_all_partenaires()
        self.table_part.setRowCount(0)
        self.combo_partenaire.clear()
        for p in partenaires:
            r = self.table_part.rowCount()
            self.table_part.insertRow(r)
            is_agents = p.get("type_fournisseur") == "agents"
            type_label = "Fournisseur d'agents" if is_agents else "Fournisseur de commerçants"
            reseau = p.get("operateur_fournis")
            if is_agents and reseau:
                type_label += f" ({reseau})"
            self.table_part.setItem(r, 0, QTableWidgetItem(p.get("nom_institution", "—")))
            self.table_part.setItem(r, 1, QTableWidgetItem(type_label))
            self.table_part.setItem(r, 2, QTableWidgetItem(p.get("departement") or "—"))
            self.table_part.setItem(r, 3, QTableWidgetItem(p.get("username", "—")))
            self.table_part.setItem(r, 4, QTableWidgetItem(p.get("email", "—")))
            statut = "✅ Actif" if p.get("is_active") else "🚫 Inactif"
            self.table_part.setItem(r, 5, QTableWidgetItem(statut))
            self.table_part.setItem(r, 6, QTableWidgetItem((p.get("created_at") or "")[:10]))
            self.table_part.item(r, 0).setData(Qt.UserRole, p["id"])
            self.combo_partenaire.addItem(p["nom_institution"], p["id"])

        # Recharger combo clients
        self.combo_client_notif.clear()
        clients = db.get_all_clients()
        for cl in clients:
            self.combo_client_notif.addItem(
                f"{cl['prenom']} {cl['nom']} ({cl['client_code']})", cl["id"])

    def _add_partenaire(self):
        dlg = PartenaireFormDialog(self.user_session["id"], self)
        if dlg.exec_() == QDialog.Accepted:
            self.refresh()

    def _on_part_selection_changed(self):
        has_sel = len(self.table_part.selectedItems()) > 0
        self.btn_delete_part.setEnabled(has_sel)

    def _delete_partenaire(self):
        row = self.table_part.currentRow()
        if row < 0:
            QMessageBox.warning(self, t("partenaires_delete_title"), t("partenaires_no_selection"))
            return
        item = self.table_part.item(row, 0)
        if not item:
            return
        partenaire_id = item.data(Qt.UserRole)
        nom_part = item.text()

        dlg = QMessageBox(self)
        dlg.setWindowTitle(t("partenaires_delete_title"))
        dlg.setText(t("partenaires_delete_msg", nom_part))
        dlg.setIcon(QMessageBox.Warning)
        btn_yes = dlg.addButton(t("msg_confirm_yes"), QMessageBox.AcceptRole)
        dlg.addButton(t("msg_cancel"), QMessageBox.RejectRole)
        dlg.exec_()
        if dlg.clickedButton() != btn_yes:
            return
        try:
            db.delete_partenaire(partenaire_id, self.user_session["id"])
            QMessageBox.information(self, "✅", t("partenaires_delete_ok", nom_part))
            self.refresh()
        except Exception as e:
            QMessageBox.critical(self, "Erreur", str(e))

    def _on_client_part_selection_changed(self):
        """Quand un client est sélectionné → affiche la date de remboursement en lecture seule."""
        row = self.table_part_clients.currentRow()
        if row < 0:
            self.grp_remboursement.setTitle("📅 Date de Remboursement (saisie par le partenaire)")
            self.lbl_client_sel_name.setText("—")
            self.lbl_date_remb_value.setText("—")
            return
        nom_item = self.table_part_clients.item(row, 1)
        nom_client = nom_item.text() if nom_item else "—"
        code_item = self.table_part_clients.item(row, 0)
        data = code_item.data(Qt.UserRole) if code_item else {}
        if isinstance(data, dict):
            date_remb = data.get("date_remboursement") or "Non définie"
        else:
            # Lire directement col 5 (Date Remboursement)
            dr_item = self.table_part_clients.item(row, 5)
            date_remb = dr_item.text() if dr_item else "Non définie"
        self.grp_remboursement.setTitle(f"📅 Remboursement — {nom_client}")
        self.lbl_client_sel_name.setText(nom_client)
        self.lbl_date_remb_value.setText(date_remb if date_remb and date_remb != "—" else "Non définie")

    def _on_partenaire_clicked(self, index):
        row = index.row()
        item = self.table_part.item(row, 0)
        if item:
            partenaire_id = item.data(Qt.UserRole)
            nom = item.text()
            if partenaire_id:
                # Titre dynamique avec nom du partenaire
                self.grp_clients.setTitle(f"👥 Clients emprunteurs — {nom}")
                self.lbl_part_sel.setText(f"Clients emprunteurs de: {nom}")
                clients = db.get_clients_partenaire(partenaire_id)
                self.table_part_clients.setRowCount(0)
                for cl in clients:
                    r = self.table_part_clients.rowCount()
                    self.table_part_clients.insertRow(r)
                    code_item = QTableWidgetItem(cl.get("client_code", "—"))
                    code_item.setData(Qt.UserRole, cl.get("client_id"))
                    self.table_part_clients.setItem(r, 0, code_item)
                    self.table_part_clients.setItem(r, 1, QTableWidgetItem(
                        f"{cl.get('prenom','')} {cl.get('nom','')}"))
                    self.table_part_clients.setItem(r, 2, QTableWidgetItem(cl.get("telephone", "—")))
                    montant = cl.get("montant_pret", 0) or 0
                    self.table_part_clients.setItem(r, 3, QTableWidgetItem(f"{montant:,.0f}"))
                    self.table_part_clients.setItem(r, 4, QTableWidgetItem(
                        (cl.get("date_pret") or "")[:10]))
                    date_remb_str = (cl.get("date_remboursement") or "")[:10]
                    item_dr = QTableWidgetItem(date_remb_str if date_remb_str else "—")
                    item_dr.setForeground(QColor(COLORS["warning"]) if date_remb_str else QColor(COLORS["text_muted"]))
                    self.table_part_clients.setItem(r, 5, item_dr)
                    score = cl.get("score_actuel", 0)
                    self.table_part_clients.setItem(r, 6, QTableWidgetItem(str(score) if score else "—"))
                    code_item.setData(Qt.UserRole, {"client_id": cl.get("client_id"), "date_remboursement": date_remb_str})
                # Réinitialiser la section remboursement
                self.grp_remboursement.setTitle("📅 Date de Remboursement (saisie par le partenaire)")
                self.lbl_client_sel_name.setText("—")
                self.lbl_date_remb_value.setText("—")

    def _envoyer_notification(self):
        partenaire_id = self.combo_partenaire.currentData()
        client_id = self.combo_client_notif.currentData()
        titre = self.f_titre_notif.text().strip()
        contenu = self.f_contenu_notif.toPlainText().strip()
        type_alerte = self.combo_alerte.currentText()

        if not partenaire_id or not client_id:
            QMessageBox.warning(self, "Erreur", "Sélectionnez un partenaire et un client.")
            return
        if not titre or not contenu:
            QMessageBox.warning(self, "Erreur", "Le titre et le message sont requis.")
            return

        db.envoyer_notification_partenaire(
            self.user_session["id"], partenaire_id, client_id, titre, contenu, type_alerte)
        QMessageBox.information(self, "Succès", "✅ Notification envoyée au partenaire!")
        self.f_titre_notif.clear()
        self.f_contenu_notif.clear()

    def retranslate_ui(self):
        """Met à jour les textes selon la langue courante."""
        if hasattr(self, 'btn_add_part'):
            self.btn_add_part.setText(t("partenaires_btn_add"))
        if hasattr(self, 'btn_delete_part'):
            self.btn_delete_part.setText(t("partenaires_btn_delete"))
        if hasattr(self, 'grp_remboursement'):
            self.grp_remboursement.setTitle("📅 Date de Remboursement (saisie par le partenaire)")


class PartenaireFormDialog(QDialog):
    """Ajout d'un fournisseur par l'administrateur. Propose un choix entre
    deux profils :
    - Fournisseur d'agents commerciaux (fournit le crédit électronique
      Mobile Money aux agents) — rattaché à un réseau (Orange/MTN/Les deux)
      et à UN département parmi les 58 départements du Cameroun, ce qui
      subdivise géographiquement les fournisseurs d'agents entre eux.
    - Fournisseur de commerçants (comportement historique) — institution
      financière (banque, IMF, coopérative) qui finance des commerçants
      souhaitant étendre leurs ventes."""

    def __init__(self, admin_id, parent=None):
        super().__init__(parent)
        self.admin_id = admin_id
        self.setWindowTitle("Nouveau Fournisseur")
        self.setMinimumWidth(480)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        lbl = QLabel("🏦 Enregistrement d'un Nouveau Fournisseur")
        lbl.setObjectName("section_title")
        layout.addWidget(lbl)

        # ── Choix du profil de fournisseur ──
        grp_type = QGroupBox("Quel type de fournisseur souhaitez-vous ajouter ?")
        type_layout = QVBoxLayout(grp_type)
        type_layout.setSpacing(6)

        self.f_rb_agents = QRadioButton(
            "Fournisseur d'agents commerciaux — fournit le crédit électronique "
            "(Mobile Money) que les agents commerciaux revendent à leurs clients.")
        self.f_rb_commercants = QRadioButton(
            "Fournisseur de commerçants — finance des commerçants (vendeurs "
            "d'articles : vêtements, etc.) qui souhaitent étendre leurs ventes, "
            "sur la base de leur historique de dépôt/retrait marchand.")
        for rb in (self.f_rb_agents, self.f_rb_commercants):
            rb.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 9pt;")
        self.f_rb_commercants.setChecked(True)

        self.f_type_group = QButtonGroup(self)
        self.f_type_group.addButton(self.f_rb_agents)
        self.f_type_group.addButton(self.f_rb_commercants)

        type_layout.addWidget(self.f_rb_agents)
        type_layout.addWidget(self.f_rb_commercants)
        layout.addWidget(grp_type)

        form = QFormLayout()
        self.f_nom = QLineEdit(); self.f_nom.setPlaceholderText("Nom de l'institution / entreprise")
        self.f_type = QComboBox()
        self.f_type.addItems(["banque", "microfinance", "IMF", "coopérative"])

        # Uniquement pour un fournisseur d'agents commerciaux : réseau
        # approvisionné et département de rattachement (obligatoire).
        self.f_operateur_fournis = QComboBox()
        self.f_operateur_fournis.addItems(OPERATORS + ["Les deux"])
        self.f_lbl_operateur_fournis = QLabel("Réseau fourni:")

        self.f_region = QComboBox()
        self.f_region.addItem("— Choisir une région —", None)
        for region in REGIONS_CAMEROUN:
            self.f_region.addItem(region, region)
        self.f_lbl_region = QLabel("Région *:")

        self.f_departement = QComboBox()
        self.f_departement.addItem("— Choisir d'abord une région —", None)
        self.f_departement.setEnabled(False)
        self.f_lbl_departement = QLabel("Département *:")

        def _on_f_region_changed():
            region = self.f_region.currentData()
            self.f_departement.blockSignals(True)
            self.f_departement.clear()
            if region:
                self.f_departement.addItem("— Choisir un département —", None)
                for dep in DEPARTEMENTS_CAMEROUN_PAR_REGION.get(region, []):
                    self.f_departement.addItem(dep, dep)
                self.f_departement.setEnabled(True)
            else:
                self.f_departement.addItem("— Choisir d'abord une région —", None)
                self.f_departement.setEnabled(False)
            self.f_departement.blockSignals(False)

        self.f_region.currentIndexChanged.connect(_on_f_region_changed)

        self.f_username = QLineEdit(); self.f_username.setPlaceholderText("Identifiant de connexion")
        self.f_password = QLineEdit(); self.f_password.setPlaceholderText("Mot de passe")
        self.f_password.setEchoMode(QLineEdit.Password)
        self.f_email = QLineEdit(); self.f_email.setPlaceholderText("Email de contact")
        self.f_adresse = QLineEdit(); self.f_adresse.setPlaceholderText("Adresse")
        self.f_contact = QLineEdit(); self.f_contact.setPlaceholderText("Contact principal")

        form.addRow("Nom Institution *:", self.f_nom)
        self.f_lbl_type = form.labelForField(self.f_type) if form.labelForField(self.f_type) else None
        form.addRow("Type:", self.f_type)
        form.addRow(self.f_lbl_operateur_fournis, self.f_operateur_fournis)
        form.addRow(self.f_lbl_region, self.f_region)
        form.addRow(self.f_lbl_departement, self.f_departement)
        form.addRow("Identifiant *:", self.f_username)
        form.addRow("Mot de passe *:", self.f_password)
        form.addRow("Email:", self.f_email)
        form.addRow("Adresse:", self.f_adresse)
        form.addRow("Contact:", self.f_contact)
        layout.addLayout(form)

        def _on_type_changed():
            is_agents = self.f_rb_agents.isChecked()
            self.f_lbl_operateur_fournis.setVisible(is_agents)
            self.f_operateur_fournis.setVisible(is_agents)
            self.f_lbl_region.setVisible(is_agents)
            self.f_region.setVisible(is_agents)
            self.f_lbl_departement.setVisible(is_agents)
            self.f_departement.setVisible(is_agents)
            self.f_type.setVisible(not is_agents)
            lbl_type = form.labelForField(self.f_type)
            if lbl_type:
                lbl_type.setVisible(not is_agents)

        self.f_rb_agents.toggled.connect(_on_type_changed)
        self.f_rb_commercants.toggled.connect(_on_type_changed)
        _on_type_changed()

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler"); btn_cancel.setObjectName("btn_flat")
        btn_save = QPushButton("💾  Enregistrer"); btn_save.setObjectName("btn_success")
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._save)
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_save)
        layout.addLayout(btn_bar)

    def _save(self):
        if not self.f_nom.text().strip() or not self.f_username.text().strip() or not self.f_password.text():
            QMessageBox.warning(self, "Erreur", "Nom, identifiant et mot de passe sont requis.")
            return
        type_fournisseur = "agents" if self.f_rb_agents.isChecked() else "commercants"
        departement = self.f_departement.currentData() if type_fournisseur == "agents" else None
        if type_fournisseur == "agents" and not departement:
            QMessageBox.warning(self, "Erreur",
                "Veuillez choisir le département de ce fournisseur d'agents commerciaux.")
            return
        data = {
            "nom_institution": self.f_nom.text().strip(),
            "type_institution": self.f_type.currentText(),
            "type_fournisseur": type_fournisseur,
            "operateur_fournis": self.f_operateur_fournis.currentText() if type_fournisseur == "agents" else None,
            "departement": departement,
            "username": self.f_username.text().strip(),
            "password": self.f_password.text(),
            "email": self.f_email.text().strip() or None,
            "adresse": self.f_adresse.text().strip(),
            "contact_principal": self.f_contact.text().strip(),
        }
        try:
            pid, uid = db.add_partenaire(data, self.admin_id)
            QMessageBox.information(self, "Succès",
                f"✅ Fournisseur créé!\n"
                f"Identifiant: {data['username']}\n"
                f"Mot de passe: {data['password']}")
            self.accept()
        except Exception as e:
            if "UNIQUE" in str(e):
                QMessageBox.warning(self, "Erreur", "Identifiant ou email déjà utilisé.")
            else:
                QMessageBox.critical(self, "Erreur", str(e))

# ─── Page Paramètres ──────────────────────────────────────────────────────────
class SettingsPage(QWidget):
    def __init__(self, user_session, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        lbl = QLabel("⚙️ Paramètres & Administration")
        lbl.setObjectName("section_title")
        layout.addWidget(lbl)

        tabs = QTabWidget()
        layout.addWidget(tabs)

        # Onglet Modèle IA — recentré uniquement sur le modèle de prévision
        # des Agents Commerciaux (l'onglet Démo et l'ancien entraînement sur
        # clients simulés ont été retirés à la demande : le modèle ne doit
        # s'entraîner que sur de vraies données réelles d'agents, importées
        # en masse via un fichier CSV/Excel).
        tab_ml = QWidget()
        ml_layout = QVBoxLayout(tab_ml)

        # ── Modèle de Prévision d'Approvisionnement des Agents Commerciaux ──
        self._build_agents_forecast_section(ml_layout)

        ml_layout.addStretch()
        tabs.addTab(tab_ml, "🤖 Modèle IA")
        self._refresh_forecast_status()

        # Onglet Utilisateurs — subdivisé en 3 parties
        tab_users = QWidget()
        users_layout = QVBoxLayout(tab_users)

        lbl_users_title = QLabel("👥 Gestion des Utilisateurs du Système")
        lbl_users_title.setStyleSheet(f"font-weight: bold; color: {COLORS['secondary']}; font-size: 10pt;")
        users_layout.addWidget(lbl_users_title)

        user_subtabs = QTabWidget()
        users_layout.addWidget(user_subtabs)

        # --- Sous-onglet Clients ---
        tab_u_clients = QWidget()
        u_clients_layout = QVBoxLayout(tab_u_clients)
        self.table_users_clients = QTableWidget(0, 6)
        self.table_users_clients.setHorizontalHeaderLabels(
            ["Identifiant", "Nom Complet", "Email", "Rôle", "Statut", "Dernière Connexion"])
        self.table_users_clients.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_users_clients.setEditTriggers(QTableWidget.NoEditTriggers)
        u_clients_layout.addWidget(self.table_users_clients)
        user_subtabs.addTab(tab_u_clients, "👤 Clients")

        # --- Sous-onglet Partenaires ---
        tab_u_part = QWidget()
        u_part_layout = QVBoxLayout(tab_u_part)
        self.table_users_partenaires = QTableWidget(0, 6)
        self.table_users_partenaires.setHorizontalHeaderLabels(
            ["Identifiant", "Nom Complet", "Email", "Rôle", "Statut", "Dernière Connexion"])
        self.table_users_partenaires.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_users_partenaires.setEditTriggers(QTableWidget.NoEditTriggers)
        u_part_layout.addWidget(self.table_users_partenaires)
        user_subtabs.addTab(tab_u_part, "🏦 Partenaires")

        # --- Sous-onglet Administrateurs ---
        tab_u_admin = QWidget()
        u_admin_layout = QVBoxLayout(tab_u_admin)
        self.table_users_admins = QTableWidget(0, 6)
        self.table_users_admins.setHorizontalHeaderLabels(
            ["Identifiant", "Nom Complet", "Email", "Rôle", "Statut", "Dernière Connexion"])
        self.table_users_admins.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_users_admins.setEditTriggers(QTableWidget.NoEditTriggers)
        u_admin_layout.addWidget(self.table_users_admins)
        user_subtabs.addTab(tab_u_admin, "👑 Administrateurs")

        btn_refresh_users = QPushButton("🔄 Rafraîchir tous les utilisateurs")
        btn_refresh_users.setObjectName("btn_flat")
        btn_refresh_users.clicked.connect(self._load_users)
        users_layout.addWidget(btn_refresh_users)
        self._load_users()
        tabs.addTab(tab_users, "👥 Utilisateurs")

        # Onglet Sécurité
        tab_sec = QWidget()
        sec_layout = QVBoxLayout(tab_sec)
        grp_pwd = QGroupBox(f"🔐 Changer Mon Mot de Passe — Compte: {self.user_session.get('username', '?')} ({self.user_session.get('role', '?')})")
        grp_pwd.setStyleSheet(f"QGroupBox {{ color: {COLORS['secondary']}; font-weight: bold; }}")
        pwd_form = QFormLayout(grp_pwd)

        lbl_who = QLabel(
            f"ℹ️  Ce formulaire modifie le mot de passe de VOTRE compte administrateur "
            f"({self.user_session.get('username', '')}), pas celui des clients ni des partenaires.\n"
            f"Pour changer le mot de passe d'un client ou partenaire, contactez directement l'utilisateur concerné."
        )
        lbl_who.setWordWrap(True)
        lbl_who.setStyleSheet(
            f"color: {COLORS['warning']}; font-size: 9pt; font-weight: normal; "
            f"background-color: {COLORS['bg_input']}; border-radius: 5px; padding: 8px;"
        )
        pwd_form.addRow(lbl_who)
        self.f_old_pwd = QLineEdit(); self.f_old_pwd.setEchoMode(QLineEdit.Password)
        self.f_new_pwd = QLineEdit(); self.f_new_pwd.setEchoMode(QLineEdit.Password)
        self.f_conf_pwd = QLineEdit(); self.f_conf_pwd.setEchoMode(QLineEdit.Password)
        pwd_form.addRow("Ancien mot de passe:", self.f_old_pwd)
        pwd_form.addRow("Nouveau mot de passe:", self.f_new_pwd)
        pwd_form.addRow("Confirmer:", self.f_conf_pwd)
        btn_change_pwd = QPushButton("🔄 Mettre à Jour")
        btn_change_pwd.clicked.connect(self._change_password)
        pwd_form.addRow("", btn_change_pwd)
        sec_layout.addWidget(grp_pwd)
        grp_backup = QGroupBox("💾 Sauvegarde")
        backup_layout = QVBoxLayout(grp_backup)
        btn_backup = QPushButton("💾  Créer Sauvegarde")
        btn_backup.setObjectName("btn_flat")
        btn_backup.clicked.connect(self._do_backup)
        backup_layout.addWidget(btn_backup)
        sec_layout.addWidget(grp_backup)
        sec_layout.addStretch()
        tabs.addTab(tab_sec, "🔐 Sécurité")

        # Onglet Audit
        tab_audit = QWidget()
        audit_layout = QVBoxLayout(tab_audit)
        self.table_audit = QTableWidget(0, 4)
        self.table_audit.setHorizontalHeaderLabels(["Date/Heure", "Utilisateur", "Action", "Détails"])
        self.table_audit.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table_audit.setEditTriggers(QTableWidget.NoEditTriggers)
        audit_layout.addWidget(self.table_audit)
        btn_refresh_audit = QPushButton("🔄 Rafraîchir")
        btn_refresh_audit.setObjectName("btn_flat")
        btn_refresh_audit.clicked.connect(self._load_audit_logs)
        audit_layout.addWidget(btn_refresh_audit)
        tabs.addTab(tab_audit, "📋 Audit")
        self._load_audit_logs()

        # Onglet Demandes de suppression (droit à l'effacement)
        tab_suppr = QWidget()
        suppr_layout = QVBoxLayout(tab_suppr)
        lbl_suppr_info = QLabel(
            "Clients ayant demandé la suppression définitive de leur compte et de "
            "leurs données. La suppression est définitive et irréversible : vérifiez "
            "l'absence de crédit en cours avant de valider.")
        lbl_suppr_info.setWordWrap(True)
        lbl_suppr_info.setStyleSheet(f"color: {COLORS['text_muted']};")
        suppr_layout.addWidget(lbl_suppr_info)
        self.table_suppr = QTableWidget(0, 4)
        self.table_suppr.setHorizontalHeaderLabels(["Client", "Code", "Demandé le", ""])
        self.table_suppr.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_suppr.setEditTriggers(QTableWidget.NoEditTriggers)
        suppr_layout.addWidget(self.table_suppr)
        btn_refresh_suppr = QPushButton("🔄 Rafraîchir")
        btn_refresh_suppr.setObjectName("btn_flat")
        btn_refresh_suppr.clicked.connect(self._load_demandes_suppression)
        suppr_layout.addWidget(btn_refresh_suppr)
        tabs.addTab(tab_suppr, "🗑️ Suppressions")
        self._load_demandes_suppression()

        # Onglet Thème
        tab_theme = QWidget()
        theme_layout = QVBoxLayout(tab_theme)
        theme_layout.setSpacing(15)
        grp_theme = QGroupBox("🎨 Choix du Thème de l'Interface")
        theme_form = QVBoxLayout(grp_theme)

        lbl_theme_info = QLabel(
            "Choisissez un thème visuel pour personnaliser l'apparence de l'application.\n"
            "Le thème sera appliqué immédiatement et sauvegardé pour vos prochaines sessions.")
        lbl_theme_info.setWordWrap(True)
        lbl_theme_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        theme_form.addWidget(lbl_theme_info)

        themes = [
            ("🌑  Sombre (par défaut)", "dark"),
            ("☀️  Clair / Light", "light"),
            ("🌊  Bleu Profond", "blue_deep"),
            ("🌿  Vert Forêt", "green_forest"),
            ("🔴  Rouge & Or (Prestige)", "red_gold"),
            ("🌸  Violet Élégant", "violet"),
        ]
        self.theme_buttons = {}
        themes_grid = QGridLayout()
        for i, (label, key) in enumerate(themes):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMinimumHeight(46)
            btn.clicked.connect(lambda checked, k=key: self._apply_theme(k))
            self.theme_buttons[key] = btn
            themes_grid.addWidget(btn, i // 2, i % 2)
        theme_form.addLayout(themes_grid)
        theme_layout.addWidget(grp_theme)
        theme_layout.addStretch()
        tabs.addTab(tab_theme, "🎨 Thème")

        # Onglet Langue
        tab_lang = QWidget()
        lang_layout = QVBoxLayout(tab_lang)
        lang_layout.setSpacing(20)

        grp_lang = QGroupBox(t("lang_group"))
        lang_inner = QVBoxLayout(grp_lang)

        lbl_lang_info = QLabel(t("lang_info"))
        lbl_lang_info.setWordWrap(True)
        lbl_lang_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        lang_inner.addWidget(lbl_lang_info)
        lang_inner.addSpacing(10)

        lang_btns_layout = QHBoxLayout()

        self.btn_lang_fr = QPushButton(t("lang_fr_btn"))
        self.btn_lang_fr.setCheckable(True)
        self.btn_lang_fr.setMinimumHeight(55)
        self.btn_lang_fr.setMinimumWidth(200)
        self.btn_lang_fr.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['bg_input']};
                color: {COLORS['text_light']};
                border: 2px solid {COLORS['border']};
                border-radius: 10px;
                font-size: 13pt;
                font-weight: bold;
            }}
            QPushButton:checked {{
                background-color: {COLORS['primary']};
                color: white;
                border: 2px solid {COLORS['secondary']};
            }}
            QPushButton:hover {{ background-color: {COLORS['primary']}; color: white; }}
        """)
        self.btn_lang_fr.setChecked(CURRENT_LANG == "fr")
        self.btn_lang_fr.clicked.connect(lambda: self._apply_language("fr"))
        lang_btns_layout.addWidget(self.btn_lang_fr)
        lang_btns_layout.addSpacing(20)

        self.btn_lang_en = QPushButton(t("lang_en_btn"))
        self.btn_lang_en.setCheckable(True)
        self.btn_lang_en.setMinimumHeight(55)
        self.btn_lang_en.setMinimumWidth(200)
        self.btn_lang_en.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['bg_input']};
                color: {COLORS['text_light']};
                border: 2px solid {COLORS['border']};
                border-radius: 10px;
                font-size: 13pt;
                font-weight: bold;
            }}
            QPushButton:checked {{
                background-color: {COLORS['primary']};
                color: white;
                border: 2px solid {COLORS['secondary']};
            }}
            QPushButton:hover {{ background-color: {COLORS['primary']}; color: white; }}
        """)
        self.btn_lang_en.setChecked(CURRENT_LANG == "en")
        self.btn_lang_en.clicked.connect(lambda: self._apply_language("en"))
        lang_btns_layout.addWidget(self.btn_lang_en)
        lang_btns_layout.addStretch()

        lang_inner.addLayout(lang_btns_layout)

        self.lbl_lang_status = QLabel()
        self.lbl_lang_status.setAlignment(Qt.AlignCenter)
        self.lbl_lang_status.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 10pt; font-weight: bold;")
        lang_inner.addWidget(self.lbl_lang_status)

        lang_layout.addWidget(grp_lang)
        lang_layout.addStretch()
        tabs.addTab(tab_lang, "🌐 Langue / Language")

    # ── Modèle de Prévision d'Approvisionnement des Agents Commerciaux
    # (déplacé depuis l'ancien onglet "⚙️ Paramètres" de la page Agents
    # Commerciaux — regroupé ici avec le modèle de scoring crédit) ────────
    def _build_agents_forecast_section(self, parent_layout):
        grp_import = QGroupBox("📥  Importer un historique réel des agents commerciaux")
        v_import = QVBoxLayout(grp_import)
        lbl_import_info = QLabel(
            "Ce module d'import sert à nourrir le modèle IA de prévision "
            "d'approvisionnement des agents avec de vraies données de terrain, "
            "au lieu de données simulées. Deux types de fichiers, complémentaires, "
            "peuvent être importés :"
        )
        lbl_import_info.setWordWrap(True)
        lbl_import_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        v_import.addWidget(lbl_import_info)

        lbl_role_ventes = QLabel(
            "• <b>Ventes / mouvements de stock</b> — l'historique réel des "
            "transactions d'un agent (ventes, réapprovisionnements, ajustements), "
            "une ligne par mouvement. Colonnes : username, operateur, "
            "type_mouvement, montant, date_mouvement, reference, notes, "
            "numero_client_fictif. Deux formats sont acceptés indifféremment "
            "(détection automatique à l'import) — celui-ci, ligne par ligne, "
            "<b>ou</b> le format hebdomadaire ci-dessous, plus simple à "
            "remplir : une ligne = un agent + une semaine, avec le montant "
            "reçu ET le montant vendu dans deux colonnes séparées "
            "(username, operateur, semaine_debut, montant_approvisionnement, "
            "montant_ventes_realisees, zone, notes). C'est ce lien explicite "
            "entre montant reçu et montant vendu, semaine après semaine, que "
            "le modèle apprend pour conseiller les fournisseurs."
        )
        lbl_role_ventes.setWordWrap(True)
        lbl_role_ventes.setTextFormat(Qt.RichText)
        lbl_role_ventes.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        v_import.addWidget(lbl_role_ventes)

        lbl_role_demandes = QLabel(
            "• <b>Demandes non servies</b> — le journal de ce qu'un agent AURAIT "
            "vendu s'il avait eu assez de stock (demandes clients servies, "
            "partiellement servies ou non servies faute de stock). C'est le "
            "signal-clé qui permet au modèle de distinguer un agent qui vend peu "
            "parce que la demande est faible d'un agent qui vend peu parce qu'il "
            "est en rupture — et donc d'éviter de sous-financer indéfiniment un "
            "agent très demandé. Colonnes obligatoires : username, operateur, "
            "date, montant_demande, montant_servi (zone, numero_client_fictif, "
            "montant_non_servi et statut sont facultatifs)."
        )
        lbl_role_demandes.setWordWrap(True)
        lbl_role_demandes.setTextFormat(Qt.RichText)
        lbl_role_demandes.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        v_import.addWidget(lbl_role_demandes)

        row_import_btns = QHBoxLayout()
        btn_import_ventes = QPushButton("📥  Importer CSV / Excel (ventes)")
        btn_import_ventes.setObjectName("btn_secondary")
        btn_import_ventes.clicked.connect(self._importer_fichier_ventes)
        row_import_btns.addWidget(btn_import_ventes)

        btn_import_demandes = QPushButton("📥  Importer CSV / Excel (demandes non servies)")
        btn_import_demandes.clicked.connect(self._importer_fichier_demandes)
        row_import_btns.addWidget(btn_import_demandes)
        row_import_btns.addStretch()
        v_import.addLayout(row_import_btns)

        row_template_btns = QHBoxLayout()
        btn_template_demandes = QPushButton("📄  Télécharger le modèle CSV (demandes non servies)")
        btn_template_demandes.setObjectName("btn_flat")
        btn_template_demandes.clicked.connect(self._telecharger_template_demandes)
        row_template_btns.addWidget(btn_template_demandes)
        row_template_btns.addStretch()
        v_import.addLayout(row_template_btns)
        parent_layout.addWidget(grp_import)

        grp_train = QGroupBox("🧠  Modèle de Prévision d'Approvisionnement des Agents")
        v_train = QVBoxLayout(grp_train)
        lbl_train_info = QLabel(
            "Une fois les données réelles importées, entraînez (ou réentraînez) le "
            "modèle de prévision. Tant qu'il n'est pas encore entraîné (données "
            "insuffisantes), le système continue de fonctionner sur les règles métier "
            "seules — aucune interruption de service."
        )
        lbl_train_info.setWordWrap(True)
        lbl_train_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        v_train.addWidget(lbl_train_info)

        self.lbl_forecast_status = QLabel()
        self.lbl_forecast_status.setWordWrap(True)
        self.lbl_forecast_status.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; border-radius: 5px; "
            f"padding: 8px; font-family: Consolas, monospace;"
        )
        v_train.addWidget(self.lbl_forecast_status)

        row_train_btn = QHBoxLayout()
        self.btn_train_forecast = QPushButton("🚀  Entraîner le Modèle avec ces données")
        self.btn_train_forecast.setObjectName("btn_success")
        self.btn_train_forecast.clicked.connect(self._train_forecast_model)
        row_train_btn.addWidget(self.btn_train_forecast)
        row_train_btn.addStretch()
        v_train.addLayout(row_train_btn)
        parent_layout.addWidget(grp_train)

        # ── Prédiction pour un agent à partir de son propre fichier ──
        # Étape 2 du flux : une fois le modèle entraîné sur le gros fichier
        # ci-dessus, on obtient la prévision d'un agent précis via son
        # fichier CSV/Excel individuel (mêmes colonnes), en deux temps bien
        # séparés : 1) importer le fichier, 2) choisir l'agent puis prédire
        # — pour pouvoir, par exemple, importer une fois et relancer la
        # prédiction plusieurs fois, ou prédire un agent déjà présent en
        # base sans réimporter de fichier.
        grp_predict = QGroupBox("🔮  Prédiction pour un Agent")
        v_predict = QVBoxLayout(grp_predict)
        lbl_predict_info = QLabel(
            "Deux étapes séparées : 1) importez le fichier CSV/Excel "
            "d'historique de ventes d'un ou plusieurs agents (l'un des deux "
            "formats ci-dessus, détaillé ou hebdomadaire — détection "
            "automatique) ; 2) choisissez l'agent dans la liste puis "
            "cliquez sur Prédire pour obtenir sa prévision de vente et son "
            "risque de rupture de stock, calculés avec le modèle entraîné."
        )
        lbl_predict_info.setWordWrap(True)
        lbl_predict_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        v_predict.addWidget(lbl_predict_info)

        row_import_predict = QHBoxLayout()
        self.btn_import_predict = QPushButton("📥  1. Importer le fichier de prédiction")
        self.btn_import_predict.setObjectName("btn_secondary")
        self.btn_import_predict.clicked.connect(self._importer_fichier_prediction)
        row_import_predict.addWidget(self.btn_import_predict)
        row_import_predict.addStretch()
        v_predict.addLayout(row_import_predict)

        row_choix_agent = QHBoxLayout()
        row_choix_agent.addWidget(QLabel("Agent :"))
        self.combo_predict_agent = QComboBox()
        self.combo_predict_agent.setMinimumWidth(320)
        row_choix_agent.addWidget(self.combo_predict_agent)
        btn_refresh_agents = QPushButton("🔄")
        btn_refresh_agents.setToolTip("Actualiser la liste des agents")
        btn_refresh_agents.setFixedWidth(36)
        btn_refresh_agents.clicked.connect(self._rafraichir_combo_predict_agent)
        row_choix_agent.addWidget(btn_refresh_agents)
        row_choix_agent.addStretch()
        v_predict.addLayout(row_choix_agent)

        row_predict_btn = QHBoxLayout()
        self.btn_predict_agent = QPushButton("🔮  2. Prédire pour cet agent")
        self.btn_predict_agent.clicked.connect(self._predire_agent_selectionne)
        row_predict_btn.addWidget(self.btn_predict_agent)
        row_predict_btn.addStretch()
        v_predict.addLayout(row_predict_btn)
        parent_layout.addWidget(grp_predict)

        self._rafraichir_combo_predict_agent()

    def _importer_fichier_ventes(self):
        chemin, _ = QFileDialog.getOpenFileName(
            self, "Importer un fichier réel de ventes / mouvements de stock",
            str(DATA_DIR), "CSV et Excel (*.csv *.xlsx *.xls);;Fichiers CSV (*.csv);;Fichiers Excel (*.xlsx *.xls)")
        if not chemin:
            return

        self._train_import_progress = QProgressDialog(
            "Importation du fichier d'entraînement en cours, veuillez patienter…",
            None, 0, 0, self)
        self._train_import_progress.setWindowTitle("Import en cours")
        self._train_import_progress.setWindowModality(Qt.WindowModal)
        self._train_import_progress.setMinimumDuration(0)
        self._train_import_progress.setCancelButton(None)
        self._train_import_progress.show()

        self._train_import_worker = CsvPredictionImportWorker(
            chemin, importateur_user_id=self.user_session["id"])
        self._train_import_worker.result_ready.connect(self._on_train_import_finished)
        self._train_import_worker.error.connect(self._on_train_import_error)
        self._train_import_worker.start()

    def _on_train_import_error(self, message: str):
        self._train_import_progress.close()
        QMessageBox.critical(self, "Erreur d'import", message)

    def _on_train_import_finished(self, rapport: dict, lignes_apercu: list):
        self._train_import_progress.close()

        msg = f"{rapport['lignes_importees']} / {rapport['lignes_traitees']} ligne(s) importée(s).\n\n"
        if rapport["erreurs"]:
            msg += f"{len(rapport['erreurs'])} erreur(s) :\n"
            for err in rapport["erreurs"][:10]:
                msg += f"  • Ligne {err['ligne']} : {err['erreur']}\n"
            if len(rapport["erreurs"]) > 10:
                msg += f"  … et {len(rapport['erreurs']) - 10} autre(s)."
        db.log_audit(self.user_session["id"], "AGENTS_IMPORT_VENTES",
                      details=f"{rapport['lignes_importees']} ligne(s) importée(s)")
        QMessageBox.information(self, "Import terminé", msg)

    def _importer_fichier_demandes(self):
        chemin, _ = QFileDialog.getOpenFileName(
            self, "Importer un fichier réel de demandes non servies",
            str(DATA_DIR), "CSV et Excel (*.csv *.xlsx *.xls);;Fichiers CSV (*.csv);;Fichiers Excel (*.xlsx *.xls)")
        if not chemin:
            return
        try:
            rapport = csv_import.importer_csv_demande_non_servie(chemin)
        except Exception as e:
            QMessageBox.critical(self, "Erreur d'import", str(e))
            return

        msg = f"{rapport['lignes_importees']} / {rapport['lignes_traitees']} ligne(s) importée(s).\n\n"
        if rapport["erreurs"]:
            msg += f"{len(rapport['erreurs'])} erreur(s) :\n"
            for err in rapport["erreurs"][:10]:
                msg += f"  • Ligne {err['ligne']} : {err['erreur']}\n"
            if len(rapport["erreurs"]) > 10:
                msg += f"  … et {len(rapport['erreurs']) - 10} autre(s)."
        db.log_audit(self.user_session["id"], "AGENTS_IMPORT_DEMANDES_NON_SERVIES",
                      details=f"{rapport['lignes_importees']} ligne(s) importée(s) depuis {chemin}")
        QMessageBox.information(self, "Import terminé", msg)

    def _telecharger_template_demandes(self):
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le modèle CSV (demandes non servies)",
            str(DATA_DIR / "modele_demandes_non_servies.csv"),
            "Fichiers CSV (*.csv)")
        if not chemin:
            return
        csv_import.generer_template_demande_non_servie_csv(chemin)
        QMessageBox.information(self, "Modèle généré", f"Modèle CSV enregistré :\n{chemin}")

    def _importer_fichier_prediction(self):
        """Étape 1/2 : importe le fichier CSV/Excel d'UN agent (mêmes
        colonnes que l'import ventes) en arrière-plan (l'UI ne se fige pas
        et une barre de progression indique que l'import est en cours), sans
        calculer de prédiction. Une fois terminé, affiche le contenu du
        fichier importé puis ajoute l'agent en tête de la liste de sélection."""
        chemin, _ = QFileDialog.getOpenFileName(
            self, "Importer le fichier de ventes d'un agent pour prédiction",
            str(DATA_DIR), "CSV et Excel (*.csv *.xlsx *.xls);;Fichiers CSV (*.csv);;Fichiers Excel (*.xlsx *.xls)")
        if not chemin:
            return

        self._predict_import_progress = QProgressDialog(
            "Importation du fichier en cours…", None, 0, 0, self)
        self._predict_import_progress.setWindowTitle("Import en cours")
        self._predict_import_progress.setWindowModality(Qt.WindowModal)
        self._predict_import_progress.setMinimumDuration(0)
        self._predict_import_progress.setCancelButton(None)
        self._predict_import_progress.show()

        self._predict_import_chemin = chemin
        self._predict_import_worker = CsvPredictionImportWorker(
            chemin, importateur_user_id=self.user_session["id"])
        self._predict_import_worker.result_ready.connect(self._on_predict_import_finished)
        self._predict_import_worker.error.connect(self._on_predict_import_error)
        self._predict_import_worker.start()

    def _on_predict_import_error(self, message: str):
        self._predict_import_progress.close()
        QMessageBox.critical(self, "Erreur d'import", message)

    def _on_predict_import_finished(self, rapport: dict, lignes_apercu: list):
        self._predict_import_progress.close()
        chemin = self._predict_import_chemin

        if not lignes_apercu:
            QMessageBox.warning(self, "Fichier vide",
                                 "Aucune ligne exploitable n'a été trouvée dans ce fichier.")
            return

        agents_fichier = []
        for ligne in lignes_apercu:
            cle = ((ligne.get("username") or "").strip(), (ligne.get("operateur") or "").strip())
            if cle[0] and cle[1] and cle not in agents_fichier:
                agents_fichier.append(cle)

        db.log_audit(self.user_session["id"], "AGENTS_IMPORT_FICHIER_PREDICTION",
                      details=f"{rapport['lignes_importees']} ligne(s) importée(s) depuis {chemin}")

        self._rafraichir_combo_predict_agent(agents_prioritaires=agents_fichier)

        tous_agents = {(a["username"], a["operateur"]): a for a in sdb.get_tous_agents_stock(actifs_seulement=False)}
        introuvables = [f"{u} ({op})" for u, op in agents_fichier if (u, op) not in tous_agents]

        resume = f"{rapport['lignes_importees']} / {rapport['lignes_traitees']} ligne(s) importée(s)."
        if introuvables:
            resume += ("\n⚠️ Agent(s) non trouvé(s) dans la base (vérifier username/operateur) : "
                        + ", ".join(introuvables))
        if rapport["erreurs"]:
            resume += f"\n{len(rapport['erreurs'])} ligne(s) en erreur lors de l'import."
        if agents_fichier:
            resume += "\n\nChoisissez l'agent dans la liste ci-dessous puis cliquez sur « 2. Prédire pour cet agent »."

        self._afficher_apercu_fichier_importe(chemin, lignes_apercu, resume)

    def _afficher_apercu_fichier_importe(self, chemin, lignes: list, resume: str):
        """Affiche le contenu du fichier qui vient d'être importé (toutes
        les colonnes, dans une table), avec un résumé du résultat de
        l'import en en-tête."""
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Contenu importé — {Path(chemin).name}")
        dlg.setMinimumSize(720, 480)
        layout = QVBoxLayout(dlg)

        lbl_resume = QLabel(resume)
        lbl_resume.setWordWrap(True)
        lbl_resume.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 9pt; padding-bottom: 4px;")
        layout.addWidget(lbl_resume)

        colonnes = list(lignes[0].keys()) if lignes else []
        table = QTableWidget(len(lignes), len(colonnes))
        table.setHorizontalHeaderLabels(colonnes)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.horizontalHeader().setStretchLastSection(True)
        for r, ligne in enumerate(lignes):
            for c, col in enumerate(colonnes):
                table.setItem(r, c, QTableWidgetItem(str(ligne.get(col, ""))))
        table.resizeColumnsToContents()
        layout.addWidget(table)

        lbl_count = QLabel(f"{len(lignes)} ligne(s) au total dans le fichier.")
        lbl_count.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        layout.addWidget(lbl_count)

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(dlg.accept)
        layout.addWidget(btn_close, alignment=Qt.AlignRight)

        dlg.exec_()

    def _rafraichir_combo_predict_agent(self, agents_prioritaires: list = None):
        """Recharge la liste déroulante d'agents disponibles pour la
        prédiction. `agents_prioritaires` (liste de (username, operateur)),
        si fourni, est placé en tête de liste — typiquement juste après un
        import de fichier de prédiction."""
        tous_agents = sdb.get_tous_agents_stock(actifs_seulement=False)
        par_cle = {(a["username"], a["operateur"]): a for a in tous_agents}

        ordre = []
        if agents_prioritaires:
            for cle in agents_prioritaires:
                if cle in par_cle and cle not in ordre:
                    ordre.append(cle)
        for a in tous_agents:
            cle = (a["username"], a["operateur"])
            if cle not in ordre:
                ordre.append(cle)

        self.combo_predict_agent.clear()
        for cle in ordre:
            a = par_cle[cle]
            label = f"{a['full_name']} ({a['username']}, {a['operateur']})"
            self.combo_predict_agent.addItem(label, a["id"])

    def _predire_agent_selectionne(self):
        """Étape 2/2 : calcule et affiche, pour l'agent sélectionné dans la
        liste déroulante, le montant reçu, le montant vendu cette semaine, et
        le montant d'approvisionnement recommandé pour la semaine prochaine
        (calculé par financement_agents.recommander_financement_agent pour
        éviter à la fois la rupture et le surplus) — indépendamment de tout
        import (l'agent peut avoir été importé plus tôt, ou déjà présent en
        base)."""
        if self.combo_predict_agent.count() == 0:
            QMessageBox.warning(self, "Aucun agent",
                                 "Aucun agent disponible. Importez d'abord un fichier "
                                 "(étape 1) ou créez un agent dans l'onglet Agents Commerciaux.")
            return

        agent_stock_id = self.combo_predict_agent.currentData()
        label_agent = self.combo_predict_agent.currentText()

        reco = fin_agents.recommander_financement_agent(agent_stock_id)
        if "erreur" in reco:
            QMessageBox.warning(self, "Prédiction indisponible", reco["erreur"])
            return

        cycle = forecast.cycle_reappro_en_cours(agent_stock_id)
        montant_recu = cycle["montant_recu"]
        montant_vendu_semaine = cycle["montant_vendu_cycle"]

        statut_libelle = {
            "deficit": "⚠️ Risque de rupture — cet agent aura besoin de plus que ce qu'il a en stock",
            "surplus": "📦 Surplus — cet agent a plus en stock que ce qu'il devrait écouler",
            "equilibre": "✅ Équilibré",
        }.get(reco["statut_financement"], reco["statut_financement"])

        msg = (
            f"{label_agent}\n\n"
            f"Montant d'approvisionnement reçu (dernier envoi) : {_fmt_fcfa_agents(montant_recu)}\n"
            f"Montant vendu au cours de la semaine : {_fmt_fcfa_agents(montant_vendu_semaine)}\n\n"
            f"➜ Montant d'approvisionnement estimé à recevoir la semaine prochaine "
            f"(pour écouler sans rupture ni surplus) : "
            f"{_fmt_fcfa_agents(reco['montant_recommande_financement'])}\n"
            f"   Stock actuellement en main chez l'agent : {_fmt_fcfa_agents(reco['stock_actuel'])}\n"
            f"   Montant à lui envoyer en plus (top-up) : {_fmt_fcfa_agents(reco['montant_a_injecter'])}\n\n"
            f"Statut : {statut_libelle}\n"
            f"Source de la prévision : {reco['source_prevision']}\n\n"
            f"{reco['explication']}"
        )
        db.log_audit(self.user_session["id"], "AGENTS_PREDICTION_INDIVIDUELLE",
                      details=f"agent_stock_id={agent_stock_id}")
        QMessageBox.information(self, "Prédiction de l'agent", msg)

    def _refresh_forecast_status(self):
        info = forecast.get_forecast_model_info()
        if not info:
            self.lbl_forecast_status.setText(
                f"❌ Aucun modèle entraîné pour l'instant (minimum requis : "
                f"{STOCK_ML_MIN_SAMPLES} échantillons de vente réels).\n"
                f"La prévision utilise uniquement les règles métier en attendant.\n"
                f"Importez un fichier réel ci-dessus puis cliquez sur "
                f"\"Entraîner le Modèle avec ces données\"."
            )
            return
        self.lbl_forecast_status.setText(
            f"✅ Modèle actif — entraîné le {info['trained_at'][:16].replace('T', ' ')}\n"
            f"Échantillons utilisés : {info['n_samples']}   "
            f"Erreur moyenne (MAE) : {_fmt_fcfa_agents(info['mae_fcfa'])}\n"
            f"Utilisé automatiquement en complément des règles métier (source « hybride »)."
        )

    def _train_forecast_model(self):
        reply = QMessageBox.question(
            self, "Confirmation",
            "Entraîner (ou réentraîner) le modèle de prévision d'approvisionnement des "
            "agents commerciaux sur l'historique réel de ventes importé ?\n\n"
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
        self.btn_train_forecast.setText("🚀  Entraîner le Modèle avec ces données")
        self._refresh_forecast_status()

        if metadata is None:
            QMessageBox.warning(
                self, "Données insuffisantes",
                f"⚠️  Pas encore assez de données réelles pour entraîner le modèle "
                f"(minimum {STOCK_ML_MIN_SAMPLES} échantillons).\n\n"
                f"Le système continue de fonctionner sur les règles métier seules. "
                f"Importez d'autres fichiers de ventes réels puis réessayez."
            )
            return

        QMessageBox.information(
            self, "Entraînement terminé",
            f"✅ Modèle de prévision entraîné avec succès !\n\n"
            f"Échantillons utilisés : {metadata['n_samples']}\n"
            f"Erreur moyenne (MAE) : {_fmt_fcfa_agents(metadata['mae_fcfa'])}\n"
            f"Entraîné le : {metadata['trained_at'][:16].replace('T', ' ')}\n\n"
            f"Ce modèle est désormais utilisé automatiquement en complément des règles "
            f"métier pour la prévision du risque de rupture des agents."
        )

    def _on_forecast_train_error(self, message: str):
        self.btn_train_forecast.setEnabled(True)
        self.btn_train_forecast.setText("🚀  Entraîner le Modèle avec ces données")
        QMessageBox.critical(self, "Erreur", f"❌ Échec de l'entraînement :\n{message}")

    def _load_users(self):
        users = db.get_all_users()
        role_icons = {
            "admin": "👑", "super_admin": "🔱", "agent": "🔧",
            "client_user": "👤", "admin_user": "👤", "partenaire": "🏦",
            "commercant": "🛍️"
        }

        def fill_table(table, filtered_users):
            table.setRowCount(0)
            for u in filtered_users:
                r = table.rowCount()
                table.insertRow(r)
                table.setItem(r, 0, QTableWidgetItem(u.get("username", "—")))
                table.setItem(r, 1, QTableWidgetItem(u.get("full_name", "—")))
                table.setItem(r, 2, QTableWidgetItem(u.get("email", "—")))
                role = u.get("role", "—")
                table.setItem(r, 3, QTableWidgetItem(f"{role_icons.get(role, '?')} {role}"))
                statut = "✅ Actif" if u.get("is_active") else "🚫 Inactif"
                item_s = QTableWidgetItem(statut)
                item_s.setForeground(QColor(COLORS["accent"] if u.get("is_active") else COLORS["danger"]))
                table.setItem(r, 4, item_s)
                table.setItem(r, 5, QTableWidgetItem((u.get("last_login") or "Jamais")[:16]))

        clients_users = [u for u in users if u.get("role") in ("client_user", "admin_user", "commercant")]
        partenaires_users = [u for u in users if u.get("role") == "partenaire"]
        admin_users = [u for u in users if u.get("role") in ("admin", "super_admin", "agent", "analyste")]

        fill_table(self.table_users_clients, clients_users)
        fill_table(self.table_users_partenaires, partenaires_users)
        fill_table(self.table_users_admins, admin_users)

    def _change_password(self):
        old = self.f_old_pwd.text()
        new = self.f_new_pwd.text()
        conf = self.f_conf_pwd.text()
        if new != conf:
            QMessageBox.warning(self, "Erreur", t("msg_pwd_mismatch"))
            return
        if len(new) < 8:
            QMessageBox.warning(self, "Erreur", t("msg_pwd_short"))
            return
        user = db.authenticate_user(self.user_session["username"], old)
        if not user or "error" in (user or {}):
            QMessageBox.warning(self, "Erreur", t("msg_pwd_wrong"))
            return
        conn = db.get_connection()
        conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                     (db.hash_password(new), self.user_session["id"]))
        conn.commit(); conn.close()
        db.log_audit(self.user_session["id"], "PASSWORD_CHANGED")
        QMessageBox.information(self, "OK", t("msg_pwd_ok"))
        for f in [self.f_old_pwd, self.f_new_pwd, self.f_conf_pwd]:
            f.clear()

    def _do_backup(self):
        path = db.backup_database()
        QMessageBox.information(self, "Backup", t("msg_backup_ok", path))

    def _apply_theme(self, theme_key: str):
        """Applique le thème sélectionné à toute l'application."""
        # Décocher tous les boutons sauf le sélectionné d'abord
        for k, btn in self.theme_buttons.items():
            btn.setChecked(k == theme_key)
        theme_palettes = {
            "dark": {
                "primary": "#1A237E", "secondary": "#00C853",
                "bg_main": "#0D1117", "bg_card": "#161B22",
                "bg_input": "#1C2128", "text_light": "#E6EDF3",
                "text_muted": "#8B949E", "border": "#30363D",
                "accent": "#00C853", "info": "#388E3C",
                "warning": "#F9A825", "danger": "#CF6679",
            },
            "light": {
                "primary": "#1565C0", "secondary": "#2E7D32",
                "bg_main": "#F5F7FA", "bg_card": "#FFFFFF",
                "bg_input": "#EFEFEF", "text_light": "#1A1A2E",
                "text_muted": "#555555", "border": "#CCCCCC",
                "accent": "#2E7D32", "info": "#1565C0",
                "warning": "#E65100", "danger": "#C62828",
            },
            "blue_deep": {
                "primary": "#0077B6", "secondary": "#00B4D8",
                "bg_main": "#03045E", "bg_card": "#0A1045",
                "bg_input": "#090D40", "text_light": "#CAF0F8",
                "text_muted": "#90E0EF", "border": "#023E8A",
                "accent": "#00B4D8", "info": "#48CAE4",
                "warning": "#FFB703", "danger": "#E63946",
            },
            "green_forest": {
                "primary": "#1B4332", "secondary": "#52B788",
                "bg_main": "#081C15", "bg_card": "#1B4332",
                "bg_input": "#2D6A4F", "text_light": "#D8F3DC",
                "text_muted": "#95D5B2", "border": "#40916C",
                "accent": "#52B788", "info": "#74C69D",
                "warning": "#F4A261", "danger": "#E76F51",
            },
            "red_gold": {
                "primary": "#9B1C1C", "secondary": "#D4AF37",
                "bg_main": "#1A0A0A", "bg_card": "#2D1515",
                "bg_input": "#3D1A1A", "text_light": "#FFF8E7",
                "text_muted": "#D4AF37", "border": "#6B2020",
                "accent": "#D4AF37", "info": "#C49A1A",
                "warning": "#F4A261", "danger": "#E63946",
            },
            "violet": {
                "primary": "#6A0572", "secondary": "#AB47BC",
                "bg_main": "#120D1E", "bg_card": "#1E1432",
                "bg_input": "#2A1D42", "text_light": "#F3E5F5",
                "text_muted": "#CE93D8", "border": "#4A148C",
                "accent": "#AB47BC", "info": "#7B1FA2",
                "warning": "#FFB300", "danger": "#E53935",
            },
        }
        palette = theme_palettes.get(theme_key, theme_palettes["dark"])
        # Mettre à jour COLORS globalement
        COLORS.update(palette)
        # Appliquer le stylesheet à toute l'application
        app = QApplication.instance()
        if app:
            from ui_components import get_stylesheet
            new_ss = get_stylesheet()
            app.setStyleSheet(new_ss)
            # Forcer la mise à jour de toutes les fenêtres ouvertes
            for widget in app.topLevelWidgets():
                widget.setStyleSheet("")
                widget.setStyleSheet(new_ss)
                widget.update()
        theme_names_fr = {
            "dark": "Sombre", "light": "Clair", "blue_deep": "Bleu Profond",
            "green_forest": "Vert Forêt", "red_gold": "Rouge & Or", "violet": "Violet Élégant"
        }
        theme_names_en = {
            "dark": "Dark", "light": "Light", "blue_deep": "Deep Blue",
            "green_forest": "Forest Green", "red_gold": "Red & Gold", "violet": "Elegant Violet"
        }
        theme_names = theme_names_en if CURRENT_LANG == "en" else theme_names_fr
        QMessageBox.information(self, "Theme" if CURRENT_LANG == "en" else "Thème",
            t("theme_applied", theme_names.get(theme_key, theme_key)))

    def _apply_language(self, lang: str):
        """Change la langue de toute l'interface."""
        apply_language_globally(lang)
        # Mettre à jour les boutons
        self.btn_lang_fr.setChecked(lang == "fr")
        self.btn_lang_en.setChecked(lang == "en")
        if lang == "fr":
            self.lbl_lang_status.setText("✅ Langue appliquée : Français 🇫🇷")
        else:
            self.lbl_lang_status.setText("✅ Language applied: English 🇬🇧")

    def retranslate_ui(self):
        """Met à jour les textes traduisibles de SettingsPage."""
        pass  # Les onglets principaux sont statiques; le contenu clé est dans les pages filles

    def _load_audit_logs(self):
        conn = db.get_connection()
        c = conn.cursor()
        c.execute("""
            SELECT al.timestamp, u.username, al.action, al.details
            FROM audit_logs al LEFT JOIN users u ON al.user_id = u.id
            ORDER BY al.timestamp DESC LIMIT 50
        """)
        rows = c.fetchall()
        conn.close()
        self.table_audit.setRowCount(0)
        for row in rows:
            r = self.table_audit.rowCount()
            self.table_audit.insertRow(r)
            self.table_audit.setItem(r, 0, QTableWidgetItem((row[0] or "—")[:16]))
            self.table_audit.setItem(r, 1, QTableWidgetItem(row[1] or "Système"))
            self.table_audit.setItem(r, 2, QTableWidgetItem(row[2] or "—"))
            self.table_audit.setItem(r, 3, QTableWidgetItem(row[3] or "—"))

    def _load_demandes_suppression(self):
        demandes = db.get_demandes_suppression()
        self.table_suppr.setRowCount(0)
        for d in demandes:
            r = self.table_suppr.rowCount()
            self.table_suppr.insertRow(r)
            self.table_suppr.setItem(r, 0, QTableWidgetItem(f"{d['prenom']} {d['nom']}"))
            self.table_suppr.setItem(r, 1, QTableWidgetItem(d['client_code']))
            self.table_suppr.setItem(r, 2, QTableWidgetItem((d['suppression_demandee_le'] or "—")[:16]))
            btn_traiter = QPushButton("🗑️ Supprimer définitivement")
            btn_traiter.setObjectName("btn_danger")
            btn_traiter.clicked.connect(lambda checked, cid=d["id"], nom=f"{d['prenom']} {d['nom']}":
                                         self._traiter_suppression(cid, nom))
            self.table_suppr.setCellWidget(r, 3, btn_traiter)

    def _traiter_suppression(self, client_id, nom_client):
        reply = QMessageBox.question(
            self, "Confirmer la suppression définitive",
            f"Supprimer définitivement {nom_client} et toutes ses données\n"
            f"(transactions, scores, messages) ? Cette action est irréversible.",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            db.delete_client(client_id, admin_id=self.user_session["id"])
            QMessageBox.information(self, "Supprimé", f"{nom_client} a été supprimé définitivement.")
            self._load_demandes_suppression()


# ─── Fenêtre Principale Admin/Agent ──────────────────────────────────────────
def _fmt_fcfa_agents(montant) -> str:
    try:
        return f"{montant:,.0f}".replace(",", " ") + " FCFA"
    except (TypeError, ValueError):
        return "—"


class AgentsDashboardPage(QWidget):
    """Tableau de bord du module Agent — ne concerne QUE les agents
    commerciaux revendeurs (Orange/MTN), pas les clients/commerçants/scores
    du reste de la plateforme : nombre d'agents enregistrés, montant
    d'approvisionnement reçu par chaque agent, et objectif hebdomadaire à
    atteindre par chaque agent."""

    def __init__(self, user_session, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self.lbl_title = QLabel("📊 Tableau de Bord — Agents Commerciaux")
        self.lbl_title.setObjectName("section_title")
        layout.addWidget(self.lbl_title)

        cards_row = QHBoxLayout()
        self.card_nb_agents = StatCard("Agents enregistrés", "0", "Orange + MTN", COLORS["primary"])
        self.card_approvisionnement = StatCard("Approvisionnement reçu", "0", "tous les agents", COLORS["secondary"])
        self.card_objectif = StatCard("Objectif hebdomadaire cumulé", "0", "tous les agents (estimé par le modèle)", COLORS["accent"])
        for c in (self.card_nb_agents, self.card_approvisionnement, self.card_objectif):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        toolbar = QHBoxLayout()
        lbl_sub = QLabel("Détail par agent")
        lbl_sub.setStyleSheet(f"font-weight: bold; color: {COLORS['text_light']};")
        toolbar.addWidget(lbl_sub)
        toolbar.addStretch()
        btn_refresh = QPushButton("🔄 Rafraîchir")
        btn_refresh.setObjectName("btn_flat")
        btn_refresh.clicked.connect(self.refresh)
        toolbar.addWidget(btn_refresh)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "Agent", "Opérateur", "Ville", "Approvisionnement reçu",
            "Objectif hebdomadaire", "Progression de la semaine"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.table, stretch=1)

        self.refresh()

    def retranslate_ui(self):
        pass

    def refresh(self):
        agents = sdb.get_tous_agents_stock(actifs_seulement=False)
        self.card_nb_agents.update_value(str(len(agents)))

        total_approvisionnement = 0.0
        total_objectif = 0.0
        self.table.setRowCount(0)
        for a in agents:
            recu = sdb.total_approvisionnement_recu(a["id"])
            objectif = a.get("objectif_hebdomadaire") or 0.0
            if not objectif:
                # Pas d'objectif défini manuellement : on utilise la
                # recommandation du modèle (montant à vendre la semaine
                # prochaine sans rupture ni surplus) si elle est disponible.
                reco = fin_agents.recommander_financement_agent(a["id"])
                if "erreur" not in reco:
                    objectif = reco.get("montant_recommande_financement") or 0.0
            vendu_semaine = sdb.total_ventes_semaine_courante(a["id"])
            total_approvisionnement += recu
            total_objectif += objectif

            row = self.table.rowCount()
            self.table.insertRow(row)
            nom = a.get("full_name") or a.get("username") or "—"
            self.table.setItem(row, 0, QTableWidgetItem(nom))
            self.table.setItem(row, 1, QTableWidgetItem(a.get("operateur") or "—"))
            self.table.setItem(row, 2, QTableWidgetItem(a.get("ville") or "—"))
            self.table.setItem(row, 3, QTableWidgetItem(_fmt_fcfa_agents(recu)))
            self.table.setItem(row, 4, QTableWidgetItem(
                _fmt_fcfa_agents(objectif) if objectif else "Non défini"))
            if objectif:
                pct = min(100, (vendu_semaine / objectif) * 100)
                item_prog = QTableWidgetItem(
                    f"{_fmt_fcfa_agents(vendu_semaine)} / {_fmt_fcfa_agents(objectif)}  ({pct:.0f} %)")
                item_prog.setForeground(QColor(
                    COLORS["primary"] if pct >= 100 else
                    COLORS["accent"] if pct >= 50 else COLORS["warning"]))
            else:
                item_prog = QTableWidgetItem(_fmt_fcfa_agents(vendu_semaine))
            self.table.setItem(row, 5, item_prog)

        self.card_approvisionnement.update_value(_fmt_fcfa_agents(total_approvisionnement))
        self.card_objectif.update_value(_fmt_fcfa_agents(total_objectif))


class AgentsCommerciauxPage(QWidget):
    """Vue fournisseur (Orange / MTN) des agents commerciaux revendeurs de
    crédit électronique : deux groupes distincts par opérateur, numéro
    commercial de chaque agent, clientèle fictive servie, et rythme de vente
    jour/semaine/mois — la donnée qui sert à décider du réapprovisionnement.
    Remplace, pour ce projet, l'ancien module « Clients » (scoring crédit
    individuel), qui n'a plus lieu d'être dans cette philosophie."""

    def __init__(self, user_session, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.lbl_title = QLabel("🧑‍💼 Agents Commerciaux — Orange & MTN")
        self.lbl_title.setObjectName("section_title")
        toolbar.addWidget(self.lbl_title)
        toolbar.addStretch()
        btn_refresh = QPushButton("🔄 Rafraîchir")
        btn_refresh.setObjectName("btn_flat")
        btn_refresh.clicked.connect(self.refresh)
        toolbar.addWidget(btn_refresh)
        layout.addLayout(toolbar)

        lbl_info = QLabel(
            "Chaque agent est identifié par son numéro commercial. Ses ventes "
            "génèrent des numéros de clients fictifs (aucune donnée client réelle "
            "Orange/MTN n'étant disponible tant que l'accord API n'est pas négocié).")
        lbl_info.setWordWrap(True)
        lbl_info.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_info)

        self.tabs = QTabWidget()
        self.table_orange = self._build_table()
        self.table_mtn = self._build_table()
        self.tabs.addTab(self.table_orange, "🟠 Agents Orange")
        self.tabs.addTab(self.table_mtn, "🟡 Agents MTN")
        layout.addWidget(self.tabs)

        self.lbl_detail_title = QLabel("Clients fictifs de l'agent sélectionné")
        self.lbl_detail_title.setStyleSheet(f"color: {COLORS['text_muted']}; font-weight: bold;")
        layout.addWidget(self.lbl_detail_title)

        self.table_clients_fictifs = QTableWidget(0, 5)
        self.table_clients_fictifs.setHorizontalHeaderLabels(
            ["Numéro client fictif", "Nb achats", "Total acheté",
             "Première vente", "Dernière vente"])
        self.table_clients_fictifs.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_clients_fictifs.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_clients_fictifs.setMaximumHeight(220)
        layout.addWidget(self.table_clients_fictifs)

        self.table_orange.itemSelectionChanged.connect(
            lambda: self._afficher_clients_fictifs(self.table_orange))
        self.table_mtn.itemSelectionChanged.connect(
            lambda: self._afficher_clients_fictifs(self.table_mtn))

    def _build_table(self) -> QTableWidget:
        table = QTableWidget(0, 7)
        table.setHorizontalHeaderLabels([
            "Agent", "N° commercial", "Ville", "Vendu aujourd'hui",
            "Vendu / 7 jours", "Vendu / 31 jours", "Clients distincts"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        return table

    def refresh(self):
        groupes = ac.get_agents_par_operateur()
        agents_orange, agents_mtn = [], []
        for operateur, agents in groupes.items():
            cible = agents_orange if "orange" in operateur.lower() else \
                    (agents_mtn if "mtn" in operateur.lower() else None)
            if cible is not None:
                cible.extend(agents)
        self._remplir_table(self.table_orange, agents_orange)
        self._remplir_table(self.table_mtn, agents_mtn)
        self.table_clients_fictifs.setRowCount(0)

    def _remplir_table(self, table: QTableWidget, agents: list):
        table.setRowCount(0)
        for agent in agents:
            resume = ac.resume_ventes_agent(agent["id"])
            row = table.rowCount()
            table.insertRow(row)
            nom = agent.get("full_name") or agent.get("username") or "—"
            valeurs = [
                nom,
                agent.get("numero_commercial") or "—",
                agent.get("ville") or "—",
                _fmt_fcfa_agents(resume["vendu_aujourdhui"]),
                _fmt_fcfa_agents(resume["vendu_7_derniers_jours"]),
                _fmt_fcfa_agents(resume["vendu_31_derniers_jours"]),
                str(resume["nb_clients_distincts"]),
            ]
            for col, val in enumerate(valeurs):
                item = QTableWidgetItem(val)
                if col == 0:
                    item.setData(Qt.UserRole, agent["id"])
                table.setItem(row, col, item)

    def _afficher_clients_fictifs(self, table: QTableWidget):
        rows = table.selectionModel().selectedRows()
        if not rows:
            return
        item = table.item(rows[0].row(), 0)
        agent_stock_id = item.data(Qt.UserRole)
        if agent_stock_id is None:
            return
        clients = ac.get_clients_fictifs_agent(agent_stock_id)
        self.table_clients_fictifs.setRowCount(0)
        for c in clients:
            row = self.table_clients_fictifs.rowCount()
            self.table_clients_fictifs.insertRow(row)
            valeurs = [
                c["numero_client_fictif"],
                str(c["nb_achats"]),
                _fmt_fcfa_agents(c["total_achats"]),
                (c.get("premiere_vente") or "")[:16],
                (c.get("derniere_vente") or "")[:16],
            ]
            for col, val in enumerate(valeurs):
                self.table_clients_fictifs.setItem(row, col, QTableWidgetItem(val))

    def retranslate_ui(self):
        pass


# =============================================================================
# ══════════════════════  MESSAGERIE (agents ↔ fournisseurs ↔ admin)  ═════════
# =============================================================================

def _contacts_agent(user_session: dict) -> list:
    """Contacts disponibles pour un agent commercial : ses fournisseurs
    (type 'agents', filtrés sur son opérateur si possible) + l'administrateur
    du système."""
    contacts = [{"key": "admin", "id": None, "role": "admin",
                 "icon": "🛡️", "label": "Administrateur du système"}]
    agent_stock = sdb.get_agent_stock_by_user_id(user_session["id"])
    operateur = agent_stock.get("operateur") if agent_stock else None
    for f in db.get_fournisseurs_agents(operateur=operateur):
        contacts.append({"key": f"user:{f['user_id']}", "id": f["user_id"], "role": None,
                          "icon": "🏦", "label": f["nom_institution"]})
    return contacts


def _contacts_fournisseur_agents(partenaire: dict) -> list:
    """Contacts disponibles pour un fournisseur d'agents commerciaux : les
    agents de son département (filtrés aussi sur le réseau qu'il fournit si
    précisé) + l'admin. Un agent sans département renseigné reste visible
    quel que soit le fournisseur (compatibilité)."""
    contacts = [{"key": "admin", "id": None, "role": "admin",
                 "icon": "🛡️", "label": "Administrateur du système"}]
    operateur_fournis = (partenaire or {}).get("operateur_fournis")
    departement_fournis = (partenaire or {}).get("departement")
    agents = sdb.get_tous_agents_stock(actifs_seulement=True)
    if operateur_fournis and operateur_fournis != "Les deux":
        agents = [a for a in agents if a.get("operateur") == operateur_fournis]
    if departement_fournis:
        agents = [a for a in agents if not a.get("departement") or a.get("departement") == departement_fournis]
    for a in agents:
        contacts.append({"key": f"user:{a['user_id']}", "id": a["user_id"], "role": None,
                          "icon": "🧑‍💼", "label": a.get("full_name") or a.get("username")})
    return contacts


def _contacts_admin() -> list:
    """Contacts disponibles pour l'administrateur : tous les agents et tous
    les fournisseurs d'agents commerciaux."""
    contacts = []
    for a in sdb.get_tous_agents_stock(actifs_seulement=True):
        contacts.append({"key": f"user:{a['user_id']}", "id": a["user_id"], "role": None,
                          "icon": "🧑‍💼", "label": f"{a.get('full_name') or a.get('username')} (agent)"})
    for f in db.get_fournisseurs_agents():
        contacts.append({"key": f"user:{f['user_id']}", "id": f["user_id"], "role": None,
                          "icon": "🏦", "label": f"{f['nom_institution']} (fournisseur)"})
    return contacts


class MessagerieWidget(QWidget):
    """Page de messagerie réutilisable : liste de contacts à gauche,
    conversation à droite. `get_contacts_fn` renvoie la liste de contacts
    disponibles pour l'utilisateur courant (agent, fournisseur ou admin)."""

    def __init__(self, user_session: dict, get_contacts_fn, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self.get_contacts_fn = get_contacts_fn
        self._contacts = []
        self._contact_courant = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        lbl_title = QLabel("💬 Messages")
        lbl_title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        split = QSplitter(Qt.Horizontal)

        self.list_contacts = QListWidget()
        self.list_contacts.setMaximumWidth(280)
        self.list_contacts.currentRowChanged.connect(self._on_contact_selected)
        split.addWidget(self.list_contacts)

        right = QWidget()
        right_layout = QVBoxLayout(right)

        self.lbl_conversation = QLabel("Sélectionnez un contact pour démarrer la conversation.")
        self.lbl_conversation.setStyleSheet(f"font-weight: bold; color: {COLORS['text_light']};")
        right_layout.addWidget(self.lbl_conversation)

        self.txt_conversation = QTextEdit()
        self.txt_conversation.setReadOnly(True)
        right_layout.addWidget(self.txt_conversation, stretch=1)

        input_row = QHBoxLayout()
        self.txt_message = QLineEdit()
        self.txt_message.setPlaceholderText("Écrire un message…")
        self.txt_message.returnPressed.connect(self._envoyer)
        input_row.addWidget(self.txt_message, stretch=1)
        self.btn_envoyer = QPushButton("Envoyer")
        self.btn_envoyer.setObjectName("btn_secondary")
        self.btn_envoyer.clicked.connect(self._envoyer)
        input_row.addWidget(self.btn_envoyer)
        right_layout.addLayout(input_row)

        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        layout.addWidget(split, stretch=1)

        self.refresh()

    def refresh(self):
        contact_key_avant = self._contact_courant["key"] if self._contact_courant else None
        self._contacts = self.get_contacts_fn()
        self.list_contacts.blockSignals(True)
        self.list_contacts.clear()
        for c in self._contacts:
            self.list_contacts.addItem(QListWidgetItem(f"{c['icon']}  {c['label']}"))
        self.list_contacts.blockSignals(False)

        if contact_key_avant:
            for i, c in enumerate(self._contacts):
                if c["key"] == contact_key_avant:
                    self.list_contacts.setCurrentRow(i)
                    return
        if self._contacts:
            self.list_contacts.setCurrentRow(0)

    def _on_contact_selected(self, row: int):
        if row < 0 or row >= len(self._contacts):
            self._contact_courant = None
            return
        self._contact_courant = self._contacts[row]
        self._charger_conversation()

    def _charger_conversation(self):
        if not self._contact_courant:
            return
        c = self._contact_courant
        self.lbl_conversation.setText(f"{c['icon']}  {c['label']}")
        db.marquer_conversation_lue(self.user_session["id"], autre_id=c["id"], autre_role=c["role"],
                                     user_role=self.user_session["role"])
        messages = db.get_conversation_messagerie(self.user_session["id"], autre_id=c["id"], autre_role=c["role"],
                                                    user_role=self.user_session["role"])
        lignes = []
        for m in messages:
            expediteur = "Vous" if m["expediteur_id"] == self.user_session["id"] else m["expediteur_nom"]
            date = (m.get("created_at") or "")[:16]
            lignes.append(f"<b>{expediteur}</b> <span style='color:{COLORS['text_muted']};font-size:8pt;'>{date}</span><br>{m['contenu']}<br>")
        self.txt_conversation.setHtml("<br>".join(lignes) if lignes else "<i>Aucun message pour l'instant.</i>")
        self.txt_conversation.verticalScrollBar().setValue(self.txt_conversation.verticalScrollBar().maximum())

    def _envoyer(self):
        if not self._contact_courant:
            return
        contenu = self.txt_message.text().strip()
        if not contenu:
            return
        c = self._contact_courant
        db.envoyer_message_agent(
            expediteur_id=self.user_session["id"], contenu=contenu,
            destinataire_id=c["id"], destinataire_role=c["role"])
        self.txt_message.clear()
        self._charger_conversation()

    def retranslate_ui(self):
        pass


# =============================================================================
# ══════════════════════  ESPACE FOURNISSEUR D'AGENTS COMMERCIAUX  ═══════════
# =============================================================================

class AgentEvolutionVenteDialog(QDialog):
    """Statut d'évolution de vente d'un agent commercial sélectionné par le
    fournisseur — reconstruit depuis l'historique réel des mouvements de
    stock de cet agent (stock_mouvements), et non depuis un simple instantané.
    Montre : la tendance (semaine en cours vs semaine précédente), l'évolution
    jour par jour, et le détail chronologique de chaque vente enregistrée."""

    def __init__(self, agent: dict, parent=None):
        super().__init__(parent)
        self.agent = agent
        self.agent_id = agent["id"]
        self.setWindowTitle(f"Évolution des ventes — {agent.get('full_name') or agent.get('username')}")
        self.setMinimumSize(760, 620)
        self._setup_ui()
        self._charger()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        nom = self.agent.get("full_name") or self.agent.get("username") or "—"
        lbl_title = QLabel(f"📊 {nom}")
        lbl_title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        infos = " — ".join(filter(None, [
            self.agent.get("operateur"),
            self.agent.get("numero_commercial"),
            self.agent.get("ville"),
            self.agent.get("departement"),
        ]))
        lbl_infos = QLabel(infos or "—")
        lbl_infos.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_infos)

        # ── Cartes de statut ──
        cards_row = QHBoxLayout()
        self.card_semaine = StatCard("Vendu cette semaine", "—", color=COLORS["primary"])
        self.card_precedente = StatCard("Vendu semaine précédente", "—", color=COLORS["info"])
        self.card_tendance = StatCard("Tendance", "—", color=COLORS["accent"])
        self.card_restant = StatCard("Restant à écouler", "—", color=COLORS["warning"])
        for card in (self.card_semaine, self.card_precedente, self.card_tendance, self.card_restant):
            cards_row.addWidget(card)
        layout.addLayout(cards_row)

        self.lbl_satisfaction = QLabel()
        self.lbl_satisfaction.setWordWrap(True)
        self.lbl_satisfaction.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(self.lbl_satisfaction)

        # ── Évolution jour par jour ──
        lbl_evo = QLabel("Évolution journalière (14 derniers jours)")
        lbl_evo.setStyleSheet(f"font-weight: bold; color: {COLORS['text_light']}; margin-top: 8px;")
        layout.addWidget(lbl_evo)

        self.table_jours = QTableWidget()
        self.table_jours.setColumnCount(3)
        self.table_jours.setHorizontalHeaderLabels(["Date", "Vendu ce jour", "Repère"])
        self.table_jours.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_jours.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_jours.setMaximumHeight(220)
        layout.addWidget(self.table_jours)

        # ── Historique détaillé des ventes ──
        lbl_hist = QLabel("Historique des ventes (stocké côté agent)")
        lbl_hist.setStyleSheet(f"font-weight: bold; color: {COLORS['text_light']}; margin-top: 8px;")
        layout.addWidget(lbl_hist)

        self.table_hist = QTableWidget()
        self.table_hist.setColumnCount(4)
        self.table_hist.setHorizontalHeaderLabels(["Date/heure", "Montant vendu", "Client", "Stock restant après"])
        self.table_hist.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table_hist, stretch=1)

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close, alignment=Qt.AlignRight)

    def _charger(self):
        try:
            mouvements = sdb.get_mouvements_agent(self.agent_id)
        except Exception as e:
            logging.getLogger(__name__).warning(f"Chargement historique agent échoué: {e}")
            mouvements = []
        ventes = [m for m in mouvements if m.get("type_mouvement") == "vente"]

        # ── Semaine en cours vs semaine précédente (tendance) ──
        maintenant = datetime.now()
        debut_semaine = maintenant - timedelta(days=maintenant.weekday())
        debut_semaine = debut_semaine.replace(hour=0, minute=0, second=0, microsecond=0)
        debut_semaine_precedente = debut_semaine - timedelta(days=7)

        def _montant_periode(debut, fin=None):
            total = 0.0
            for m in ventes:
                try:
                    d = datetime.fromisoformat(m["date_mouvement"])
                except (ValueError, TypeError):
                    continue
                if d >= debut and (fin is None or d < fin):
                    total += m.get("montant") or 0.0
            return total

        vendu_semaine = _montant_periode(debut_semaine)
        vendu_semaine_precedente = _montant_periode(debut_semaine_precedente, debut_semaine)

        if vendu_semaine_precedente > 0:
            variation_pct = (vendu_semaine - vendu_semaine_precedente) / vendu_semaine_precedente * 100
        else:
            variation_pct = 100.0 if vendu_semaine > 0 else 0.0

        if variation_pct > 5:
            tendance_txt, tendance_couleur = f"⬆ +{variation_pct:.0f} %", COLORS["primary"]
        elif variation_pct < -5:
            tendance_txt, tendance_couleur = f"⬇ {variation_pct:.0f} %", COLORS["danger"]
        else:
            tendance_txt, tendance_couleur = "➡ stable", COLORS["info"]

        objectif = self.agent.get("objectif_hebdomadaire") or self.agent.get("stock_initial_cycle") or 0.0
        restant = max(0.0, objectif - vendu_semaine)

        self.card_semaine.update_value(f"{vendu_semaine:,.0f} FCFA".replace(",", " "))
        self.card_precedente.update_value(f"{vendu_semaine_precedente:,.0f} FCFA".replace(",", " "))
        self.card_tendance.update_value(tendance_txt)
        self.card_restant.update_value(f"{restant:,.0f} FCFA".replace(",", " "))

        try:
            satisf = sdb.get_taux_satisfaction_agent(self.agent_id, depuis_jours=30)
            montant_non_servi = f"{satisf['total_non_servi']:,.0f}".replace(",", " ")
            self.lbl_satisfaction.setText(
                f"Taux de satisfaction de la demande (30 derniers jours) : "
                f"{satisf['taux_satisfaction'] * 100:.0f} % — "
                f"{satisf['nb_demandes']} demande(s) enregistrée(s), "
                f"{montant_non_servi} FCFA de demande non servie")
        except Exception:
            self.lbl_satisfaction.setText("")

        # ── Évolution journalière (14 derniers jours) ──
        seuil_14j = maintenant - timedelta(days=14)
        totaux_par_jour = {}
        for m in ventes:
            try:
                d = datetime.fromisoformat(m["date_mouvement"])
            except (ValueError, TypeError):
                continue
            if d < seuil_14j:
                continue
            jour = d.strftime("%Y-%m-%d")
            totaux_par_jour[jour] = totaux_par_jour.get(jour, 0.0) + (m.get("montant") or 0.0)

        jours_tries = sorted(totaux_par_jour.keys())
        max_jour = max(totaux_par_jour.values()) if totaux_par_jour else 0.0
        self.table_jours.setRowCount(0)
        for jour in jours_tries:
            montant = totaux_par_jour[jour]
            row = self.table_jours.rowCount()
            self.table_jours.insertRow(row)
            self.table_jours.setItem(row, 0, QTableWidgetItem(jour))
            self.table_jours.setItem(row, 1, QTableWidgetItem(f"{montant:,.0f} FCFA".replace(",", " ")))
            nb_blocs = int((montant / max_jour) * 20) if max_jour else 0
            self.table_jours.setItem(row, 2, QTableWidgetItem("█" * nb_blocs))

        # ── Historique détaillé (les plus récentes en premier) ──
        self.table_hist.setRowCount(0)
        for m in reversed(ventes):
            row = self.table_hist.rowCount()
            self.table_hist.insertRow(row)
            self.table_hist.setItem(row, 0, QTableWidgetItem(str(m.get("date_mouvement") or "—")))
            self.table_hist.setItem(row, 1, QTableWidgetItem(
                f"{(m.get('montant') or 0):,.0f} FCFA".replace(",", " ")))
            self.table_hist.setItem(row, 2, QTableWidgetItem(m.get("numero_client_fictif") or "—"))
            self.table_hist.setItem(row, 3, QTableWidgetItem(
                f"{(m.get('stock_apres') or 0):,.0f} FCFA".replace(",", " ")))

        if not ventes:
            self.lbl_satisfaction.setText(
                (self.lbl_satisfaction.text() + "\n" if self.lbl_satisfaction.text() else "")
                + "Aucune vente enregistrée pour le moment dans l'historique de cet agent.")


class FournisseurAgentsFinancementPage(QWidget):
    """Vue fournisseur (financement_agents.py) : montant recommandé pour
    chaque agent au prochain cycle de réapprovisionnement, filtrée sur le
    réseau que ce fournisseur approvisionne s'il en a précisé un."""

    def __init__(self, partenaire: dict, parent=None):
        super().__init__(parent)
        self.partenaire = partenaire or {}
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        lbl_title = QLabel("💰 Besoins de financement des agents commerciaux")
        lbl_title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        sub = self.partenaire.get("operateur_fournis") or "Tous réseaux"
        lbl_sub = QLabel(f"Réseau fourni : {sub}")
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_sub)

        self.lbl_synthese = QLabel()
        self.lbl_synthese.setWordWrap(True)
        layout.addWidget(self.lbl_synthese)

        btn_refresh = QPushButton("🔄 Actualiser")
        btn_refresh.clicked.connect(self.refresh)
        layout.addWidget(btn_refresh, alignment=Qt.AlignLeft)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            ["Agent", "Ville", "Stock actuel", "Montant recommandé", "À injecter", "Statut"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table, stretch=1)

        self.refresh()

    def refresh(self):
        operateur = self.partenaire.get("operateur_fournis")
        operateur = operateur if operateur and operateur != "Les deux" else None
        try:
            recos = fin_agents.recommandations_financement_tous_agents(operateur=operateur)
            synth = fin_agents.synthese_besoin_financement(operateur=operateur)
        except Exception as e:
            logging.getLogger(__name__).warning(f"Chargement financement fournisseur échoué: {e}")
            recos, synth = [], {}

        if synth:
            self.lbl_synthese.setText(
                f"{synth.get('nb_agents', 0)} agent(s) — "
                f"{synth.get('nb_agents_deficit', 0)} en déficit, "
                f"{synth.get('nb_agents_surplus', 0)} en surplus — "
                f"Total à injecter au prochain cycle : {synth.get('total_a_injecter', 0):,.0f} FCFA".replace(",", " "))

        self.table.setRowCount(0)
        statut_colors = {"deficit": COLORS["danger"], "surplus": COLORS["warning"],
                          "equilibre": COLORS["primary"]}
        for r in recos:
            row = self.table.rowCount()
            self.table.insertRow(row)
            valeurs = [
                r["agent_nom"], r.get("ville") or "—",
                f"{r['stock_actuel']:,.0f} FCFA".replace(",", " "),
                f"{r['montant_recommande_financement']:,.0f} FCFA".replace(",", " "),
                f"{r['montant_a_injecter']:,.0f} FCFA".replace(",", " "),
                r["statut_financement"].capitalize(),
            ]
            for col, val in enumerate(valeurs):
                item = QTableWidgetItem(val)
                if col == 5:
                    item.setForeground(QColor(statut_colors.get(r["statut_financement"], COLORS["text_light"])))
                self.table.setItem(row, col, item)

    def retranslate_ui(self):
        pass


class FournisseurAgentsVentesPage(QWidget):
    """Vue fournisseur : évolution de vente de ses agents commerciaux
    (stock initial du cycle en cours, montant vendu depuis le début de la
    semaine, montant restant à écouler pour atteindre l'objectif
    hebdomadaire) — filtrée sur le réseau et le département de ce
    fournisseur, comme la messagerie et le financement."""

    def __init__(self, partenaire: dict, parent=None):
        super().__init__(parent)
        self.partenaire = partenaire or {}
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        lbl_title = QLabel("📈 Évolution des ventes de vos agents commerciaux")
        lbl_title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS['secondary']};")
        layout.addWidget(lbl_title)

        reseau = self.partenaire.get("operateur_fournis") or "Tous réseaux"
        departement = self.partenaire.get("departement") or "Tous départements"
        lbl_sub = QLabel(f"Réseau fourni : {reseau}  —  Département : {departement}")
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")
        layout.addWidget(lbl_sub)

        # ── Totaux globaux, mis en avant : vente totale et restant total
        # à écouler pour l'ensemble des agents commerciaux de ce fournisseur ──
        cards_row = QHBoxLayout()
        self.card_total_vendu = StatCard("Vente totale — tous les agents", "—", color=COLORS["primary"])
        self.card_total_restant = StatCard("Restant total à écouler — tous les agents", "—", color=COLORS["warning"])
        cards_row.addWidget(self.card_total_vendu)
        cards_row.addWidget(self.card_total_restant)
        layout.addLayout(cards_row)

        self.lbl_synthese = QLabel()
        self.lbl_synthese.setWordWrap(True)
        layout.addWidget(self.lbl_synthese)

        actions_row = QHBoxLayout()
        btn_refresh = QPushButton("🔄 Actualiser")
        btn_refresh.clicked.connect(self.refresh)
        actions_row.addWidget(btn_refresh)

        btn_historique = QPushButton("📊 Voir l'évolution de l'agent sélectionné")
        btn_historique.clicked.connect(self._voir_historique_agent_selectionne)
        actions_row.addWidget(btn_historique)
        actions_row.addStretch()
        layout.addLayout(actions_row)

        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "Agent", "Ville", "Stock initial (cycle)", "Vendu cette semaine",
            "Objectif hebdomadaire", "Restant à écouler", "Progression"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.cellDoubleClicked.connect(lambda row, col: self._ouvrir_historique(row))
        layout.addWidget(self.table, stretch=1)

        self._agents_courants = []
        self.refresh()

    def _agents_filtres(self) -> list:
        operateur = self.partenaire.get("operateur_fournis")
        operateur = operateur if operateur and operateur != "Les deux" else None
        departement = self.partenaire.get("departement")
        agents = sdb.get_tous_agents_stock(actifs_seulement=True)
        if operateur:
            agents = [a for a in agents if a.get("operateur") == operateur]
        if departement:
            agents = [a for a in agents if not a.get("departement") or a.get("departement") == departement]
        return agents

    def refresh(self):
        try:
            agents = self._agents_filtres()
        except Exception as e:
            logging.getLogger(__name__).warning(f"Chargement évolution ventes fournisseur échoué: {e}")
            agents = []

        self.table.setRowCount(0)
        self._agents_courants = agents
        total_vendu = 0.0
        total_restant = 0.0
        nb_objectif_atteint = 0
        for a in agents:
            montant_initial = a.get("stock_initial_cycle") or 0.0
            vendu_semaine = sdb.total_ventes_semaine_courante(a["id"])
            objectif = a.get("objectif_hebdomadaire") or montant_initial
            restant = max(0.0, objectif - vendu_semaine)
            progression = (vendu_semaine / objectif * 100) if objectif else 0.0
            total_vendu += vendu_semaine
            total_restant += restant
            if restant <= 0:
                nb_objectif_atteint += 1

            row = self.table.rowCount()
            self.table.insertRow(row)
            valeurs = [
                a.get("full_name") or a.get("username") or "—",
                a.get("ville") or "—",
                f"{montant_initial:,.0f} FCFA".replace(",", " "),
                f"{vendu_semaine:,.0f} FCFA".replace(",", " "),
                f"{objectif:,.0f} FCFA".replace(",", " "),
                f"{restant:,.0f} FCFA".replace(",", " "),
                f"{min(100.0, progression):.0f} %",
            ]
            for col, val in enumerate(valeurs):
                item = QTableWidgetItem(val)
                if col == 6:
                    couleur = COLORS["accent"] if restant <= 0 else (
                        COLORS["warning"] if progression < 50 else COLORS["info"])
                    item.setForeground(QColor(couleur))
                self.table.setItem(row, col, item)

        self.card_total_vendu.update_value(f"{total_vendu:,.0f} FCFA".replace(",", " "))
        self.card_total_restant.update_value(f"{total_restant:,.0f} FCFA".replace(",", " "))
        self.lbl_synthese.setText(
            f"{len(agents)} agent(s) — "
            f"{nb_objectif_atteint} objectif(s) hebdomadaire(s) déjà atteint(s)".replace(",", " "))

    def _ouvrir_historique(self, row: int):
        if row < 0 or row >= len(self._agents_courants):
            return
        agent = self._agents_courants[row]
        dialog = AgentEvolutionVenteDialog(agent, parent=self)
        dialog.exec_()

    def _voir_historique_agent_selectionne(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            QMessageBox.information(self, "Aucune sélection",
                                     "Sélectionnez d'abord un agent dans le tableau (clic sur sa ligne).")
            return
        self._ouvrir_historique(rows[0].row())

    def retranslate_ui(self):
        pass


class FournisseurAgentsWindow(QMainWindow):
    """Interface d'un fournisseur d'agents commerciaux (fournit le crédit
    électronique que les agents revendent) : visibilité sur les besoins de
    réapprovisionnement + messagerie avec les agents et l'administrateur."""

    def __init__(self, user_session: dict):
        super().__init__()
        self.user_session = user_session
        self.partenaire = user_session.get("partenaire_info") or \
                           db.get_partenaire_by_user_id(user_session["id"])
        nom = self.partenaire["nom_institution"] if self.partenaire else "—"
        self.setWindowTitle(f"{APP_NAME} — Espace Fournisseur: {nom}")
        self.setMinimumSize(900, 600)
        self.resize(1200, 750)
        self._setup_ui()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setFixedWidth(220)
        sidebar.setStyleSheet(f"QFrame {{ background-color: {COLORS['bg_card']}; border-right: 1px solid {COLORS['border']}; }}")
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(10, 15, 10, 15)
        sb.setSpacing(5)

        lbl_logo = QLabel("🏦")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 30pt;")
        sb.addWidget(lbl_logo)

        nom_inst = self.partenaire["nom_institution"] if self.partenaire else "Fournisseur"
        lbl_app = QLabel(nom_inst)
        lbl_app.setAlignment(Qt.AlignCenter)
        lbl_app.setWordWrap(True)
        lbl_app.setStyleSheet(f"color: {COLORS['secondary']}; font-weight: bold; font-size: 9pt;")
        sb.addWidget(lbl_app)

        sep = QFrame(); sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"color: {COLORS['border']};")
        sb.addWidget(sep)

        nav_items = [("💰", "Financement", "financement"), ("📈", "Évolution des ventes", "ventes"),
                     ("💬", "Messages", "messages")]
        self.nav_buttons = {}
        for icon, label, key in nav_items:
            btn = QPushButton(f"  {icon}  {label}")
            btn.setCheckable(True)
            btn.setFixedHeight(40)
            btn.setStyleSheet(f"""
                QPushButton {{ background-color: transparent; color: {COLORS['text_muted']};
                    border: none; border-radius: 6px; text-align: left; padding-left: 10px; font-size: 10pt; }}
                QPushButton:hover {{ background-color: {COLORS['bg_input']}; color: {COLORS['text_light']}; }}
                QPushButton:checked {{ background-color: {COLORS['primary']}; color: white; font-weight: bold; }}
            """)
            btn.clicked.connect(lambda checked, k=key: self._navigate(k))
            sb.addWidget(btn)
            self.nav_buttons[key] = btn

        sb.addStretch()

        lbl_user = QLabel(f"👤 {self.user_session['full_name']}")
        lbl_user.setWordWrap(True)
        lbl_user.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt; padding: 5px;")
        sb.addWidget(lbl_user)

        btn_logout = QPushButton("🚪  Déconnexion")
        btn_logout.setObjectName("btn_flat")
        btn_logout.clicked.connect(self._logout)
        sb.addWidget(btn_logout)

        main_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.stack.setContentsMargins(15, 15, 15, 15)
        main_layout.addWidget(self.stack)

        self.page_financement = FournisseurAgentsFinancementPage(self.partenaire)
        self.page_ventes = FournisseurAgentsVentesPage(self.partenaire)
        self.page_messages = MessagerieWidget(
            self.user_session, lambda: _contacts_fournisseur_agents(self.partenaire))

        self.stack.addWidget(self.page_financement)
        self.stack.addWidget(self.page_ventes)
        self.stack.addWidget(self.page_messages)

        self._navigate("financement")

    def _navigate(self, key):
        pages = {"financement": 0, "ventes": 1, "messages": 2}
        self.stack.setCurrentIndex(pages.get(key, 0))
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == key)
        if key == "financement":
            self.page_financement.refresh()
        elif key == "messages":
            self.page_messages.refresh()

    def _logout(self):
        reply = QMessageBox.question(self, "Déconnexion", "Voulez-vous vous déconnecter?",
                                      QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.close()
            home = HomeWindow()
            home.setStyleSheet(get_stylesheet())
            home.login_success.connect(_on_login_success)
            if home.exec_() != QDialog.Accepted:
                QApplication.quit()


# =============================================================================
# ══════════════════════  ESPACE STOCK — AGENT COMMERCIAL (vue simplifiée)  ══
# =============================================================================

class AgentStockPage(QWidget):
    """Vue Stock simplifiée réservée au rôle 'agent' : contrairement à la
    page complète (StockRedistributionPage, réservée à l'administration),
    elle n'affiche que ce dont l'agent a besoin — le montant initial de son
    approvisionnement en cours, ce qu'il a vendu cette semaine, ce qu'il lui
    reste en stock, et ce qu'il lui reste à écouler pour atteindre son
    objectif de la semaine. Ces chiffres sont alimentés soit par ses
    déclarations manuelles, soit — s'il y a consenti à l'inscription — par
    l'exploitation automatique de ses messages de transaction."""

    def __init__(self, user_session: dict, parent=None):
        super().__init__(parent)
        self.user_session = user_session
        self._setup_ui()

    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(15)

        lbl_title = QLabel("📦 Mon Stock")
        lbl_title.setObjectName("title")
        outer.addWidget(lbl_title)

        lbl_sub = QLabel("Ce que vous avez reçu, ce que vous avez vendu cette semaine, "
                          "et ce qu'il vous reste à écouler pour atteindre votre objectif.")
        lbl_sub.setObjectName("subtitle")
        lbl_sub.setWordWrap(True)
        outer.addWidget(lbl_sub)

        # Bandeau de consentement, affiché uniquement si l'agent n'a pas (encore)
        # autorisé l'accès à ses messages de transaction.
        self.frame_consent = QFrame()
        self.frame_consent.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_input']}; border: 1px solid {COLORS['warning']}; "
            f"border-radius: 6px; }}")
        consent_layout = QHBoxLayout(self.frame_consent)
        lbl_consent = QLabel(
            "💬 Autorisez l'accès à vos messages de transaction (SMS Mobile Money) pour que "
            "votre approvisionnement et vos ventes soient suivis automatiquement.")
        lbl_consent.setWordWrap(True)
        lbl_consent.setStyleSheet(f"color: {COLORS['text_light']};")
        consent_layout.addWidget(lbl_consent, stretch=1)
        btn_consent = QPushButton("Autoriser")
        btn_consent.setObjectName("btn_secondary")
        btn_consent.clicked.connect(self._autoriser_acces_messages)
        consent_layout.addWidget(btn_consent)
        outer.addWidget(self.frame_consent)

        actions = QHBoxLayout()
        btn_refresh = QPushButton("🔄  Actualiser")
        btn_refresh.clicked.connect(self.refresh)
        actions.addWidget(btn_refresh)
        btn_approv = QPushButton("📥  Déclarer mon approvisionnement")
        btn_approv.setObjectName("btn_secondary")
        btn_approv.clicked.connect(self._declarer_approvisionnement)
        actions.addWidget(btn_approv)
        btn_vente = QPushButton("🧾  Enregistrer une vente")
        btn_vente.setObjectName("btn_secondary")
        btn_vente.clicked.connect(self._enregistrer_vente)
        actions.addWidget(btn_vente)
        actions.addStretch()
        outer.addLayout(actions)

        self.cartes_container = QVBoxLayout()
        outer.addLayout(self.cartes_container)
        outer.addStretch()

        self.refresh()

    def _make_bloc_operateur(self, agent_stock: dict) -> QWidget:
        bloc = QGroupBox(f"📡 {agent_stock['operateur']}"
                          + (f" — n° {agent_stock['numero_commercial']}" if agent_stock.get("numero_commercial") else ""))
        v = QVBoxLayout(bloc)

        montant_initial = agent_stock.get("stock_initial_cycle") or 0.0
        stock_restant = agent_stock.get("stock_actuel") or 0.0
        vendu_semaine = sdb.total_ventes_semaine_courante(agent_stock["id"])
        objectif = agent_stock.get("objectif_hebdomadaire") or montant_initial
        reste_a_ecouler = max(0.0, objectif - vendu_semaine)
        dernier_reappro = sdb.dernier_reapprovisionnement(agent_stock["id"])

        date_reappro = agent_stock.get("date_debut_cycle", "")
        if dernier_reappro and dernier_reappro.get("date_mouvement"):
            date_reappro = dernier_reappro["date_mouvement"]
        date_affichee = date_reappro[:10] if date_reappro else "—"

        lbl_recu = QLabel(
            f"Vous avez reçu <b>{montant_initial:,.0f} FCFA</b> le {date_affichee}.".replace(",", " "))
        lbl_recu.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 10pt;")
        v.addWidget(lbl_recu)

        cards = QHBoxLayout()
        cards.addWidget(self._make_stat_card("Montant initial d'approvisionnement",
                                              f"{montant_initial:,.0f} FCFA".replace(",", " ")))
        cards.addWidget(self._make_stat_card("Vendu cette semaine",
                                              f"{vendu_semaine:,.0f} FCFA".replace(",", " "), COLORS["accent"]))
        cards.addWidget(self._make_stat_card("Stock restant",
                                              f"{stock_restant:,.0f} FCFA".replace(",", " "), COLORS["info"]))
        v.addLayout(cards)

        if reste_a_ecouler > 0:
            lbl_objectif = QLabel(
                f"🎯 Il vous reste <b>{reste_a_ecouler:,.0f} FCFA</b> à écouler cette semaine "
                f"pour atteindre votre objectif de {objectif:,.0f} FCFA.".replace(",", " "))
            lbl_objectif.setStyleSheet(f"color: {COLORS['warning']}; font-size: 10pt; padding-top: 6px;")
        else:
            lbl_objectif = QLabel(f"🎉 Objectif de la semaine atteint ({objectif:,.0f} FCFA) !".replace(",", " "))
            lbl_objectif.setStyleSheet(f"color: {COLORS['accent']}; font-size: 10pt; padding-top: 6px;")
        lbl_objectif.setWordWrap(True)
        v.addWidget(lbl_objectif)

        barre = QProgressBar()
        barre.setRange(0, 100)
        pct = int(min(100, (vendu_semaine / objectif) * 100)) if objectif else 0
        barre.setValue(pct)
        barre.setFormat(f"{pct}% de l'objectif hebdomadaire")
        v.addWidget(barre)

        return bloc

    def _make_stat_card(self, title: str, value: str, color: str = None) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_card']}; border-radius: 8px; padding: 10px; }}")
        v = QVBoxLayout(card)
        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {color or COLORS['text_light']};")
        lbl_t = QLabel(title)
        lbl_t.setWordWrap(True)
        lbl_t.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
        v.addWidget(lbl_v)
        v.addWidget(lbl_t)
        return card

    def refresh(self):
        while self.cartes_container.count():
            item = self.cartes_container.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        autorisation = db.get_connection().execute(
            "SELECT autorisation_acces_messages FROM users WHERE id=?", (self.user_session["id"],)
        ).fetchone()
        a_autorise = bool(autorisation[0]) if autorisation else False
        self.frame_consent.setVisible(not a_autorise)

        agents_stock = sdb.get_tous_agent_stock_par_user(self.user_session["id"])
        if not agents_stock:
            lbl_vide = QLabel("Aucun stock enregistré pour l'instant. Cliquez sur "
                               "« 📥 Déclarer mon approvisionnement » ci-dessus pour "
                               "démarrer votre premier cycle.")
            lbl_vide.setWordWrap(True)
            lbl_vide.setStyleSheet(f"color: {COLORS['text_muted']};")
            self.cartes_container.addWidget(lbl_vide)
            return

        for agent_stock in agents_stock:
            self.cartes_container.addWidget(self._make_bloc_operateur(agent_stock))

    def _autoriser_acces_messages(self):
        db.definir_autorisation_acces_messages(self.user_session["id"], True)
        self.refresh()

    def _declarer_approvisionnement(self):
        agents_stock = sdb.get_tous_agent_stock_par_user(self.user_session["id"])
        operateur_actuel = agents_stock[0]["operateur"] if agents_stock else None
        ville_actuelle = agents_stock[0].get("ville") if agents_stock else None
        quartier_actuel = agents_stock[0].get("quartier") if agents_stock else None

        dlg = ApprovisionnementDialog(operateur_actuel, ville_actuelle, quartier_actuel, parent=self)
        if dlg.exec_() == QDialog.Accepted:
            values = dlg.get_values()
            try:
                sdb.creer_ou_maj_agent_stock(
                    user_id=self.user_session["id"], operateur=values["operateur"],
                    ville=values["ville"], quartier=values["quartier"],
                    stock_initial=values["montant"])
                db.log_audit(self.user_session["id"], "AGENT_DECLARE_APPROVISIONNEMENT",
                              details=f"{values['montant']} FCFA ({values['operateur']})")
                self.refresh()
                QMessageBox.information(self, "Approvisionnement déclaré",
                                         f"{values['montant']:,.0f} FCFA enregistrés comme nouveau "
                                         f"stock de départ pour cette semaine.".replace(",", " "))
            except Exception as e:
                QMessageBox.critical(self, "Erreur", f"Impossible d'enregistrer : {e}")

    def _enregistrer_vente(self):
        agents_stock = sdb.get_tous_agent_stock_par_user(self.user_session["id"])
        if not agents_stock:
            QMessageBox.warning(self, "Aucun stock",
                                 "Déclarez d'abord votre approvisionnement (bouton ci-dessus) "
                                 "pour démarrer votre cycle de stock.")
            return
        agents_pour_dialog = [
            {"id": a["id"], "full_name": self.user_session["full_name"],
             "operateur": a["operateur"], "numero_commercial": a.get("numero_commercial")}
            for a in agents_stock
        ]
        dlg = VenteDialog(agents_pour_dialog, parent=self)
        if dlg.exec_() == QDialog.Accepted:
            values = dlg.get_values()
            try:
                sdb.enregistrer_vente(
                    agent_stock_id=values["agent_stock_id"], montant=values["montant"],
                    source="manuel", numero_client_fictif=values["numero_client_fictif"])
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", f"Impossible d'enregistrer la vente : {e}")

    def retranslate_ui(self):
        pass


class MainWindow(QMainWindow):
    def __init__(self, user_session: dict):
        super().__init__()
        self.user_session = user_session
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — {user_session['full_name']}")
        self.setMinimumSize(1024, 680)
        self.resize(1300, 800)
        self._setup_ui()
        self._setup_timer()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setMinimumWidth(180)
        sidebar.setMaximumWidth(240)
        sidebar.setFixedWidth(225)
        sidebar.setStyleSheet(f"QFrame {{ background-color: {COLORS['bg_card']}; border-right: 1px solid {COLORS['border']}; }}")
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(10, 15, 10, 15)
        sidebar_layout.setSpacing(5)

        lbl_logo = QLabel("💳")
        lbl_logo.setAlignment(Qt.AlignCenter)
        lbl_logo.setStyleSheet("font-size: 32pt; margin-bottom: 5px;")
        sidebar_layout.addWidget(lbl_logo)

        lbl_app = QLabel(APP_NAME)
        lbl_app.setAlignment(Qt.AlignCenter)
        lbl_app.setWordWrap(True)
        lbl_app.setStyleSheet(f"color: {COLORS['secondary']}; font-weight: bold; font-size: 10pt;")
        sidebar_layout.addWidget(lbl_app)

        sidebar_layout.addWidget(self._separator())

        # L'onglet "Partenaires" (gestion des institutions finançant les
        # commerçants) n'a pas sa place dans l'espace d'un agent commercial :
        # il est remplacé par une messagerie lui permettant de communiquer
        # avec ses fournisseurs et l'administrateur du système. Les rôles
        # admin/analyste conservent "Partenaires" et gagnent aussi "Messages"
        # pour pouvoir répondre aux agents et fournisseurs.
        self._is_agent = self.user_session["role"] == "agent"
        if self._is_agent:
            nav_items = [
                ("📊", t("nav_dashboard"), "dashboard"),
                ("🧑‍💼", "Agents Commerciaux", "agents"),
                ("📦", "Stock & Redistribution", "stock"),
                ("💬", "Messages", "messages"),
                ("⚙️", t("nav_settings"), "settings"),
            ]
        else:
            nav_items = [
                ("📊", t("nav_dashboard"), "dashboard"),
                ("🧑‍💼", "Agents Commerciaux", "agents"),
                ("📦", "Stock & Redistribution", "stock"),
                ("🏦", t("nav_partenaires"), "partenaires"),
                ("💬", "Messages", "messages"),
                ("⚙️", t("nav_settings"), "settings"),
            ]
        self.nav_buttons = {}
        for icon, label, key in nav_items:
            btn = QPushButton(f"  {icon}  {label}")
            btn.setCheckable(True)
            btn.setFixedHeight(42)
            btn.setStyleSheet(f"""
                QPushButton {{ background-color: transparent; color: {COLORS['text_muted']};
                    border: none; border-radius: 6px; text-align: left; padding-left: 10px; font-size: 10pt; }}
                QPushButton:hover {{ background-color: {COLORS['bg_input']}; color: {COLORS['text_light']}; }}
                QPushButton:checked {{ background-color: {COLORS['primary']}; color: white; font-weight: bold; }}
            """)
            btn.clicked.connect(lambda checked, k=key: self._navigate(k))
            sidebar_layout.addWidget(btn)
            self.nav_buttons[key] = btn

        # Badge messages non lus
        self.lbl_msg_badge = QLabel()
        self.lbl_msg_badge.setAlignment(Qt.AlignCenter)
        self.lbl_msg_badge.setStyleSheet(f"color: {COLORS['danger']}; font-size: 8pt;")
        sidebar_layout.addWidget(self.lbl_msg_badge)

        sidebar_layout.addStretch()
        sidebar_layout.addWidget(self._separator())

        lbl_user = QLabel(f"👤 {self.user_session['full_name']}")
        lbl_user.setWordWrap(True)
        lbl_user.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt; padding: 5px;")
        sidebar_layout.addWidget(lbl_user)

        role_icons = {"admin": "👑 Admin", "agent": "🔧 Agent", "analyste": "📊 Analyste"}
        lbl_role = QLabel(role_icons.get(self.user_session["role"], self.user_session["role"]))
        lbl_role.setStyleSheet(f"color: {COLORS['secondary']}; font-size: 8pt; padding: 0 5px;")
        sidebar_layout.addWidget(lbl_role)

        btn_logout = QPushButton("🚪  Déconnexion")
        btn_logout.setObjectName("btn_flat")
        btn_logout.clicked.connect(self._logout)
        sidebar_layout.addWidget(btn_logout)

        main_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.stack.setContentsMargins(15, 15, 15, 15)
        main_layout.addWidget(self.stack)

        self.page_dashboard = AgentsDashboardPage(self.user_session) if self._is_agent else DashboardPage()
        self.page_agents = AgentsCommerciauxPage(self.user_session)
        self.page_stock = AgentStockPage(self.user_session) if self._is_agent \
            else StockRedistributionPage(self.user_session)
        self.page_messages = MessagerieWidget(self.user_session, lambda: _contacts_agent(self.user_session)) \
            if self._is_agent else MessagerieWidget(self.user_session, _contacts_admin)
        self.page_settings = SettingsPage(self.user_session)

        pages = [self.page_dashboard, self.page_agents, self.page_stock]
        if self._is_agent:
            pages += [self.page_messages, self.page_settings]
        else:
            self.page_partenaires = PartenairesAdminPage(self.user_session)
            pages += [self.page_partenaires, self.page_messages, self.page_settings]

        for page in pages:
            self.stack.addWidget(page)

        self._navigate("dashboard")

        self.statusBar().setStyleSheet(
            f"background-color: {COLORS['bg_card']}; color: {COLORS['text_muted']}; font-size: 8pt;")
        self.statusBar().showMessage(
            f"✅ Connecté: {self.user_session['username']} ({self.user_session['role']}) | {APP_NAME} v{APP_VERSION}")

    def _separator(self):
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet(f"color: {COLORS['border']};")
        return line

    def _page_index_map(self):
        if self._is_agent:
            return {"dashboard": 0, "agents": 1, "stock": 2, "messages": 3, "settings": 4}
        return {"dashboard": 0, "agents": 1, "stock": 2, "partenaires": 3, "messages": 4, "settings": 5}

    def _navigate(self, page_key: str):
        idx = self._page_index_map().get(page_key, 0)
        self.stack.setCurrentIndex(idx)
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == page_key)
        if page_key == "dashboard":
            self.page_dashboard.refresh()
        elif page_key == "agents":
            self.page_agents.refresh()
        elif page_key == "stock":
            self.page_stock.refresh()
        elif page_key == "partenaires" and not self._is_agent:
            self.page_partenaires.refresh()
        elif page_key == "messages":
            self.page_messages.refresh()

    def _refresh_language(self):
        """Met à jour tous les textes de la fenêtre principale selon la langue courante."""
        # Titre fenêtre
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — {self.user_session['full_name']}")
        # Boutons navigation sidebar
        nav_labels = {
            "dashboard": ("📊", t("nav_dashboard")),
            "agents": ("🧑‍💼", "Agents Commerciaux"),
            "partenaires": ("🏦", t("nav_partenaires")),
            "messages": ("💬", "Messages"),
            "settings": ("⚙️", t("nav_settings")),
        }
        for key, (icon, label) in nav_labels.items():
            if key in self.nav_buttons:
                self.nav_buttons[key].setText(f"  {icon}  {label}")
        # Rafraîchir le contenu de toutes les pages
        pages = [self.page_dashboard, self.page_agents, self.page_stock]
        if not self._is_agent:
            pages.append(self.page_partenaires)
        pages += [self.page_messages, self.page_settings]
        for page in pages:
            if hasattr(page, 'retranslate_ui'):
                page.retranslate_ui()
        # Rafraîchir la page courante pour recharger les données avec les nouvelles colonnes
        idx = self.stack.currentIndex()
        pages_keys = list(self._page_index_map().keys())
        if idx < len(pages_keys):
            self._navigate(pages_keys[idx])

    def _setup_timer(self):
        self.timer = QTimer()
        self.timer.timeout.connect(lambda: self.page_dashboard.refresh())
        self.timer.start(300_000)

    def _logout(self):
        reply = QMessageBox.question(self, "Déconnexion", "Voulez-vous vous déconnecter?",
                                     QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            db.invalidate_session(self.user_session.get("token"))
            db.log_audit(self.user_session["id"], "LOGOUT")
            self.close()
            home = HomeWindow()
            home.setStyleSheet(get_stylesheet())
            home.login_success.connect(_on_login_success)
            if home.exec_() != QDialog.Accepted:
                QApplication.quit()


# ─── Routage selon le rôle ────────────────────────────────────────────────────
def _on_login_success(user_session):
    global main_window
    role = user_session.get("role")
    if role == "partenaire":
        partenaire_info = user_session.get("partenaire_info") or db.get_partenaire_by_user_id(user_session["id"])
        if (partenaire_info or {}).get("type_fournisseur") == "agents":
            main_window = FournisseurAgentsWindow(user_session)
        else:
            main_window = PartenaireWindow(user_session)
    elif role == "commercant":
        main_window = CommercantWindow(user_session)
    elif role in ("client_user", "admin_user"):
        main_window = ClientUserWindow(user_session)
    else:
        # admin, super_admin, agent, analyste → interface complète
        main_window = MainWindow(user_session)
    main_window.setStyleSheet(get_stylesheet())
    main_window.show()


# ─── Point d'Entrée ───────────────────────────────────────────────────────────
def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    db.init_database()
    sdb.init_stock_tables()
    db.cleanup_expired_sessions()
    app.setStyleSheet(get_stylesheet())

    home = HomeWindow()
    home.login_success.connect(_on_login_success)

    if home.exec_() != QDialog.Accepted:
        sys.exit(0)

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
