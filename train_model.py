# =============================================================================
# CréditScore AI Cameroun - Entraînement du modèle ML (ligne de commande)
# =============================================================================
"""
Usage :
    python train_model.py                # entraîne avec les valeurs par défaut
    python train_model.py --n 1000       # entraîne sur 1000 clients simulés

À exécuter au moins une fois avant le premier lancement de l'application
(main.py), afin que ml_engine.calculate_score() dispose d'un modèle ML.
Peut aussi être relancé depuis l'application (Paramètres > Modèle IA).
"""
import argparse
import json
from ml_model import train_model


def main():
    parser = argparse.ArgumentParser(description="Entraîne le modèle ML de scoring crédit.")
    parser.add_argument("--n", type=int, default=600,
                         help="Nombre de clients simulés pour l'entraînement (défaut: 600)")
    parser.add_argument("--test-size", type=float, default=0.25,
                         help="Proportion du jeu de test (défaut: 0.25)")
    args = parser.parse_args()

    print(f"Entraînement du modèle sur {args.n} clients simulés...")
    metadata = train_model(n_clients=args.n, test_size=args.test_size)

    print("\n✅ Modèle entraîné et sauvegardé avec succès.\n")
    print("── Métriques (jeu de test) ──────────────────────────")
    for k, v in metadata["metrics"].items():
        print(f"  {k:>10} : {v}")
    print("\n── Top 5 features les plus importantes ──────────────")
    for feat, importance in metadata["feature_importances"][:5]:
        print(f"  {feat:<28} {importance}")
    print(f"\nÉchantillons : {metadata['n_samples_train']} train / "
          f"{metadata['n_samples_test']} test")
    print(f"Répartition des profils simulés : {metadata['repartition_profils']}")


if __name__ == "__main__":
    main()
