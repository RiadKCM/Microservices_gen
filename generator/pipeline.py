"""
pipeline.py — Orchestrateur du pipeline complet
Enchaîne les 5 modules et collecte toutes les métriques.
"""

import os
import time
import json
from datetime import datetime
from pathlib import Path

from .llm_client    import LLMClient
from .module1_parser  import PRDParser
from .module2_openapi import OpenAPIGenerator
from .module3_code    import CodeGenerator
from .module4_infra   import InfraGenerator
from .module5_validator import Validator, RunMetrics


class Pipeline:
    """Orchestrateur du pipeline de génération de microservices."""

    def __init__(self, model_name: str):
        """
        Args:
            model_name : "gpt4" | "claude" | "mistral" | "llama"
        """
        self.model_name = model_name
        self.llm        = LLMClient(model_name)

        self.parser    = PRDParser(self.llm)
        self.openapi   = OpenAPIGenerator(self.llm)
        self.code_gen  = CodeGenerator(self.llm)
        self.infra_gen = InfraGenerator()
        self.validator = Validator(self.llm)

    def run(
        self,
        prd_text:      str,
        output_dir:    str,
        with_feedback: bool = True,
        verbose:       bool = True
    ) -> dict:
        """
        Exécute le pipeline complet.

        Returns:
            {
              "manifest":    dict,
              "openapi":     dict,
              "code_files":  dict,
              "infra_files": dict,
              "metrics":     RunMetrics,
              "output_dir":  str,
              "success":     bool,
            }
        """
        t_start = time.time()
        result  = {}
        ts      = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Répertoire de sortie horodaté
        run_dir = os.path.join(output_dir, f"{self.model_name}_{ts}")
        os.makedirs(run_dir, exist_ok=True)

        try:
            # ── Module 1 : PRD → Manifest ──────────────────────────
            if verbose:
                print(f"\n[Pipeline] ── Module 1 : Analyse du PRD…")
            manifest = self.parser.parse(prd_text)
            if verbose:
                print(self.parser.summary(manifest))
            result["manifest"] = manifest

            # ── Module 2 : Manifest → OpenAPI ─────────────────────
            if verbose:
                print(f"\n[Pipeline] ── Module 2 : Génération OpenAPI…")
            openapi_result = self.openapi.generate(manifest)
            result["openapi"] = openapi_result
            if verbose:
                status = "✓ Valide" if openapi_result["valid"] else "✗ Invalide"
                print(f"[Pipeline] OpenAPI : {status}")

            # Sauvegarde openapi.yaml
            openapi_path = os.path.join(run_dir, "openapi.yaml")
            self.openapi.save(openapi_result["yaml_str"], openapi_path)

            # ── Module 3 : OpenAPI → Code FastAPI ─────────────────
            if verbose:
                print(f"\n[Pipeline] ── Module 3 : Génération du code…")
            code_files = self.code_gen.generate(
                openapi_result["yaml_str"], manifest
            )
            result["code_files"] = code_files
            if verbose:
                n_files = len([k for k in code_files if not k.startswith("_")])
                print(f"[Pipeline] Code : {n_files} fichiers générés")

            # ── Module 4 : Infra ──────────────────────────────────
            if verbose:
                print(f"\n[Pipeline] ── Module 4 : Génération infrastructure…")
            infra_files = self.infra_gen.generate(manifest)
            result["infra_files"] = infra_files

            # ── Module 5 : Validation + Feedback ─────────────────
            if verbose:
                mode = "avec feedback loop" if with_feedback else "sans feedback"
                print(f"\n[Pipeline] ── Module 5 : Validation ({mode})…")
            final_files, metrics = self.validator.validate_and_fix(
                code_files,
                openapi_valid=openapi_result["valid"],
                with_feedback=with_feedback,
            )
            result["metrics"] = metrics

            # Sauvegarde des fichiers finaux
            code_dir  = os.path.join(run_dir, "app")
            infra_dir = run_dir
            self.validator.save_output(final_files, code_dir)
            self.infra_gen.save(infra_files, infra_dir)

            # Sauvegarde du manifest
            with open(os.path.join(run_dir, "manifest.json"), "w",
                      encoding="utf-8") as f:
                m = {k: v for k, v in manifest.items()
                     if not k.startswith("_")}
                json.dump(m, f, indent=2, ensure_ascii=False)

            result["success"]    = metrics.success
            result["output_dir"] = run_dir

            if verbose:
                self._print_summary(metrics, time.time() - t_start)

        except Exception as exc:
            result["success"] = False
            result["error"]   = str(exc)
            print(f"\n[Pipeline] ERREUR FATALE : {exc}")
            raise

        return result

    def _print_summary(self, m: RunMetrics, total_s: float):
        """Affiche un résumé des métriques en console."""
        print("\n" + "="*50)
        print(f"  RÉSULTATS DU PIPELINE ({self.model_name})")
        print("="*50)
        print(f"  Succès          : {'✓ OUI' if m.success else '✗ NON'}")
        print(f"  Tests           : {m.tests_passed}/{m.tests_total} "
              f"({m.test_pass_rate*100:.1f}%)")
        print(f"  OpenAPI valide  : {'✓' if m.openapi_valid else '✗'}")
        print(f"  Score pylint    : {m.pylint_score:.1f}/10")
        print(f"  Complexité      : {m.cyclomatic_complexity:.1f}")
        print(f"  Itérations      : {m.feedback_iterations}")
        print(f"  Tokens totaux   : {m.total_input_tokens + m.total_output_tokens}")
        print(f"  Temps total     : {total_s:.1f}s")
        print("="*50)
