# =============================================================================
# CréditScore AI Cameroun - Entraînement du modèle de prévision de demande
# =============================================================================
"""
Usage :
    python train_forecast_model.py

À exécuter une fois que suffisamment de données RÉELLES (import CSV / saisie
manuelle) ont été accumulées dans stock_mouvements — contrairement à
train_model.py (scoring crédit) qui s'entraîne sur des données simulées,
ce modèle a besoin d'historique de vente réel pour être fiable. Si les
données sont encore insuffisantes, le script l'indique clairement et
n'écrase aucun modèle existant : l'application continue de fonctionner
sur les règles seules (demand_forecast._prevision_regles).
"""
import database as db
import stock_database as sdb
from demand_forecast import train_forecast_model
from config import STOCK_ML_MIN_SAMPLES


def main():
    db.init_database()
    sdb.init_stock_tables()

    print(f"Vérification des données disponibles (minimum requis : {STOCK_ML_MIN_SAMPLES} échantillons)...")
    metadata = train_forecast_model()

    if metadata is None:
        print("\n⚠️  Pas encore assez de données réelles pour entraîner le modèle.")
        print("Le système continue de fonctionner sur les règles métier seules.")
        print("Continuez à importer les déclarations de stock (CSV ou saisie manuelle) "
              "puis relancez cette commande plus tard.")
        return

    print("\n✅ Modèle de prévision entraîné et sauvegardé avec succès.\n")
    print(f"  Échantillons utilisés : {metadata['n_samples']}")
    print(f"  Erreur moyenne (MAE)  : {metadata['mae_fcfa']} FCFA")
    print(f"  Entraîné le           : {metadata['trained_at']}")
    print("\nCe modèle est maintenant utilisé automatiquement par demand_forecast.predict_epuisement() "
          "en complément des règles métier.")


if __name__ == "__main__":
    main()
