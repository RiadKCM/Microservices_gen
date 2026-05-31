#!/usr/bin/env python3
"""
generate.py — Interface en ligne de commande du générateur.

Usage :
    python generate.py --prd experiments/prd/prd_simple.txt --llm gpt4
    python generate.py --prd mon_prd.txt --llm claude --no-feedback
"""

import argparse
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from generator.pipeline import Pipeline


def main():
    parser = argparse.ArgumentParser(
        description="Générateur de microservices piloté par LLM — M2 PoC"
    )
    parser.add_argument(
        "--prd", required=True,
        help="Chemin vers le fichier PRD texte"
    )
    parser.add_argument(
        "--llm", required=True,
        choices=["gpt4", "claude", "mistral", "llama"],
        help="Modèle LLM à utiliser"
    )
    parser.add_argument(
        "--output", default="results",
        help="Répertoire de sortie (défaut : results/)"
    )
    parser.add_argument(
        "--no-feedback", action="store_true",
        help="Désactiver la boucle de rétroaction"
    )
    args = parser.parse_args()

    # Lecture du PRD
    if not os.path.exists(args.prd):
        print(f"ERREUR : fichier PRD introuvable : {args.prd}")
        sys.exit(1)

    with open(args.prd, encoding="utf-8") as f:
        prd_text = f.read()

    print(f"\n Générateur de microservices — LLM : {args.llm.upper()}")
    print(f" PRD      : {args.prd}")
    print(f" Feedback : {'NON' if args.no_feedback else 'OUI'}")
    print(f" Sortie   : {args.output}/\n")

    # Exécution du pipeline
    pipeline = Pipeline(model_name=args.llm)
    result = pipeline.run(
        prd_text=prd_text,
        output_dir=args.output,
        with_feedback=not args.no_feedback,
        verbose=True,
    )

    if result["success"]:
        print(f"\n Microservice généré avec succès !")
        print(f" Répertoire : {result['output_dir']}")
    else:
        print(f"\n Génération terminée avec des erreurs.")
        print(f" Vérifiez les logs dans : {result.get('output_dir', args.output)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
