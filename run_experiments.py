#!/usr/bin/env python3
"""
run_experiments.py — Lance les 120 expérimentations automatiquement.
4 LLMs × 3 complexités × 2 modes (feedback/no-feedback) × 5 runs = 120

Usage :
    python run_experiments.py                    # Toutes les 120
    python run_experiments.py --llm gpt4         # Un seul LLM
    python run_experiments.py --complexity simple # Une seule complexité
    python run_experiments.py --runs 1           # 1 run par combinaison
"""

import argparse
import csv
import json
import os
import sys
import time
import traceback
from datetime import datetime
from itertools import product

sys.path.insert(0, os.path.dirname(__file__))

from generator.pipeline import Pipeline

# ------------------------------------------------------------------
# Configuration expérimentale
# ------------------------------------------------------------------

LLMS        = ["gpt4", "claude", "mistral", "llama"]
COMPLEXITIES = ["simple", "medium", "complex"]
MODES        = [True, False]   # with_feedback
N_RUNS       = 5

PRD_FILES = {
    "simple":  "experiments/prd/prd_simple.txt",
    "medium":  "experiments/prd/prd_medium.txt",
    "complex": "experiments/prd/prd_complex.txt",
}

RESULTS_CSV = "results/experiments_results.csv"

CSV_HEADERS = [
    "run_id", "llm", "complexity", "feedback_mode", "run_number",
    "timestamp",
    # Fonctionnalité
    "tests_total", "tests_passed", "tests_failed", "test_pass_rate",
    "openapi_valid", "docker_build_ok", "service_starts",
    # Qualité
    "pylint_score", "cyclomatic_complexity",
    # Efficacité
    "generation_time_s", "feedback_iterations",
    "total_input_tokens", "total_output_tokens",
    # Résultat global
    "success", "error",
]


# ------------------------------------------------------------------
# Fonctions utilitaires
# ------------------------------------------------------------------

def load_prd(complexity: str) -> str:
    path = PRD_FILES[complexity]
    if not os.path.exists(path):
        raise FileNotFoundError(f"PRD introuvable : {path}")
    with open(path, encoding="utf-8") as f:
        return f.read()


def ensure_results_dir():
    os.makedirs("results", exist_ok=True)
    # Crée le CSV avec les headers si inexistant
    if not os.path.exists(RESULTS_CSV):
        with open(RESULTS_CSV, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
            writer.writeheader()


def append_result(row: dict):
    with open(RESULTS_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        writer.writerow(row)


def print_progress(current: int, total: int, llm: str,
                   complexity: str, mode: str, run: int):
    pct = (current / total) * 100
    print(f"\n{'='*60}")
    print(f"  EXP {current}/{total} ({pct:.0f}%) | "
          f"LLM={llm} | {complexity} | {mode} | run={run}")
    print(f"{'='*60}")


# ------------------------------------------------------------------
# Runner principal
# ------------------------------------------------------------------

def run_all(
    llms:         list = None,
    complexities: list = None,
    n_runs:       int  = N_RUNS
):
    llms         = llms or LLMS
    complexities = complexities or COMPLEXITIES
    ensure_results_dir()

    combinations = list(product(llms, complexities, MODES))
    total        = len(combinations) * n_runs
    current      = 0

    print(f"\n DÉMARRAGE DES EXPÉRIMENTATIONS")
    print(f" Combinaisons : {len(combinations)}")
    print(f" Runs par combinaison : {n_runs}")
    print(f" Total : {total} expérimentations\n")

    for llm, complexity, with_feedback in combinations:
        mode_str = "feedback" if with_feedback else "no-feedback"

        # Chargement du PRD
        try:
            prd_text = load_prd(complexity)
        except FileNotFoundError as exc:
            print(f"[SKIP] {exc}")
            continue

        for run_num in range(1, n_runs + 1):
            current += 1
            print_progress(current, total, llm, complexity, mode_str, run_num)

            run_id = f"{llm}_{complexity}_{mode_str}_r{run_num}"
            row = {
                "run_id":       run_id,
                "llm":          llm,
                "complexity":   complexity,
                "feedback_mode": "with" if with_feedback else "without",
                "run_number":   run_num,
                "timestamp":    datetime.now().isoformat(),
                "error":        "",
            }

            try:
                pipeline = Pipeline(model_name=llm)
                result   = pipeline.run(
                    prd_text=prd_text,
                    output_dir=f"results/{llm}/{complexity}/{mode_str}",
                    with_feedback=with_feedback,
                    verbose=True,
                )

                # Extraction des métriques
                m = result.get("metrics")
                if m:
                    row.update(m.to_dict())

            except Exception as exc:
                print(f"[ERREUR] {run_id} : {exc}")
                traceback.print_exc()
                row["success"] = False
                row["error"]   = str(exc)[:500]

            # Valeurs par défaut pour les champs manquants
            for h in CSV_HEADERS:
                if h not in row:
                    row[h] = ""

            append_result(row)
            print(f"  → Résultat : {'SUCCÈS' if row.get('success') else 'ÉCHEC'} "
                  f"| Tests : {row.get('tests_passed', 0)}/{row.get('tests_total', 0)}")

            # Pause entre les appels API pour éviter le rate-limit
            time.sleep(2)

    print(f"\n EXPÉRIMENTATIONS TERMINÉES")
    print(f" Résultats → {RESULTS_CSV}")


# ------------------------------------------------------------------
# Point d'entrée CLI
# ------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Runner d'expérimentations — PoC M2"
    )
    parser.add_argument(
        "--llm", choices=LLMS, nargs="+",
        help="LLM(s) à tester (défaut : tous)"
    )
    parser.add_argument(
        "--complexity", choices=COMPLEXITIES, nargs="+",
        help="Complexité(s) à tester (défaut : toutes)"
    )
    parser.add_argument(
        "--runs", type=int, default=N_RUNS,
        help=f"Nombre de runs par combinaison (défaut : {N_RUNS})"
    )
    args = parser.parse_args()

    run_all(
        llms=args.llm,
        complexities=args.complexity,
        n_runs=args.runs,
    )


if __name__ == "__main__":
    main()
