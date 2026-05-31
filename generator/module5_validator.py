"""
Module 5 — Validation + Boucle de rétroaction
Entrée  : fichiers générés (dict {filename: content})
Sortie  : fichiers corrigés + métriques complètes
"""

import os
import re
import time
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from .llm_client import LLMClient
from .module3_code import CodeGenerator


# ------------------------------------------------------------------
# Structures de données
# ------------------------------------------------------------------

@dataclass
class RunMetrics:
    """Métriques collectées pour un run d'expérimentation."""
    # Fonctionnalité
    tests_total:      int   = 0
    tests_passed:     int   = 0
    tests_failed:     int   = 0
    test_pass_rate:   float = 0.0
    openapi_valid:    bool  = False
    docker_build_ok:  bool  = False
    service_starts:   bool  = False

    # Qualité code
    pylint_score:     float = 0.0
    cyclomatic_complexity: float = 0.0

    # Efficacité
    generation_time_s:   float = 0.0
    feedback_iterations: int   = 0
    total_input_tokens:  int   = 0
    total_output_tokens: int   = 0

    # Métadonnées
    success: bool  = False
    errors:  list  = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "tests_total":           self.tests_total,
            "tests_passed":          self.tests_passed,
            "tests_failed":          self.tests_failed,
            "test_pass_rate":        round(self.test_pass_rate, 3),
            "openapi_valid":         self.openapi_valid,
            "docker_build_ok":       self.docker_build_ok,
            "service_starts":        self.service_starts,
            "pylint_score":          round(self.pylint_score, 2),
            "cyclomatic_complexity": round(self.cyclomatic_complexity, 2),
            "generation_time_s":     round(self.generation_time_s, 2),
            "feedback_iterations":   self.feedback_iterations,
            "total_input_tokens":    self.total_input_tokens,
            "total_output_tokens":   self.total_output_tokens,
            "success":               self.success,
        }


# ------------------------------------------------------------------
# Classe principale
# ------------------------------------------------------------------

class Validator:
    """Module 5 : Valide le code généré et pilote la boucle de correction."""

    MAX_ITERATIONS = int(os.getenv("MAX_FEEDBACK_ITERATIONS", "3"))

    def __init__(self, llm_client: LLMClient):
        self.llm          = llm_client
        self.code_gen     = CodeGenerator(llm_client)

    def validate_and_fix(
        self,
        code_files: dict,
        openapi_valid: bool,
        with_feedback: bool = True
    ) -> tuple[dict, RunMetrics]:
        """
        Lance les tests, corrige les erreurs, collecte les métriques.

        Args:
            code_files    : {filename: content} du Module 3
            openapi_valid : résultat validation OpenAPI du Module 2
            with_feedback : activer la boucle de correction LLM

        Returns:
            (fichiers_finaux, métriques)
        """
        metrics = RunMetrics()
        metrics.openapi_valid = openapi_valid
        t_start = time.time()

        # Comptage des tokens déjà consommés (Module 3)
        for key in ("_meta", "_meta_fix"):
            if key in code_files:
                meta = code_files[key]
                metrics.total_input_tokens  += meta.get("input_tokens", 0)
                metrics.total_output_tokens += meta.get("output_tokens", 0)

        # Boucle de validation / correction
        current_files = {k: v for k, v in code_files.items()
                        if not k.startswith("_")}

        for iteration in range(self.MAX_ITERATIONS if with_feedback else 1):
            metrics.feedback_iterations = iteration

            with tempfile.TemporaryDirectory() as tmpdir:
                # 1. Écrire les fichiers (strip markdown fences au passage)
                self._write_files(current_files, tmpdir)

                # 2. Vérification syntaxique Python avant pytest
                #    Si le LLM a généré du texte au lieu de code, on détecte
                #    l'erreur ici et on déclenche la boucle de correction.
                syntax_errors = self._check_python_syntax(tmpdir)
                if syntax_errors:
                    syntax_report = "\n".join(syntax_errors)
                    print(
                        f"[Module5] Itération {iteration+1} — "
                        f"Erreurs de syntaxe Python détectées :\n"
                        f"{syntax_report}"
                    )
                    # Pas de tests possibles : on force l'échec pour corriger
                    test_result = {
                        "passed": 0,
                        "failed": len(syntax_errors),
                        "total":  len(syntax_errors),
                        "stdout": "",
                        "stderr": syntax_report,
                        "returncode": 1,
                    }
                else:
                    # 3. Lancer pytest (seulement si syntaxe OK)
                    test_result = self._run_pytest(tmpdir)

                metrics.tests_total  = test_result["total"]
                metrics.tests_passed = test_result["passed"]
                metrics.tests_failed = test_result["failed"]
                if test_result["total"] > 0:
                    metrics.test_pass_rate = (
                        test_result["passed"] / test_result["total"]
                    )

                # 4. Qualité du code (seulement si syntaxe OK)
                if not syntax_errors:
                    pylint = self._run_pylint(tmpdir)
                    metrics.pylint_score = pylint["score"]

                    radon = self._run_radon(tmpdir)
                    metrics.cyclomatic_complexity = radon["avg_complexity"]

                # 5. Succès ?
                if test_result["failed"] == 0 and test_result["total"] > 0:
                    metrics.success = True
                    break

                # 6. Correction LLM si demandée
                if with_feedback and iteration < self.MAX_ITERATIONS - 1:
                    errors = test_result["stderr"]
                    if not errors.strip():
                        errors = test_result["stdout"]
                    print(
                        f"[Module5] Itération {iteration+1} — "
                        f"{test_result['failed']} erreur(s)/test(s) en échec. "
                        f"Correction LLM…"
                    )
                    current_files = self.code_gen.fix(current_files, errors)

                    # Comptage tokens correction
                    if "_meta_fix" in current_files:
                        m = current_files["_meta_fix"]
                        metrics.total_input_tokens  += m.get("input_tokens", 0)
                        metrics.total_output_tokens += m.get("output_tokens", 0)

        metrics.generation_time_s = time.time() - t_start
        return current_files, metrics

    # ------------------------------------------------------------------
    # Exécution des outils de mesure
    # ------------------------------------------------------------------

    def _run_pytest(self, workdir: str) -> dict:
        """Lance pytest dans le répertoire de travail."""
        result = subprocess.run(
            ["python", "-m", "pytest", "tests/", "-v",
             "--tb=short", "--no-header", "-q"],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=60
        )
        stdout = result.stdout
        stderr = result.stderr

        # Parse les résultats
        passed = len(re.findall(r"\bPASSED\b", stdout))
        failed = len(re.findall(r"\bFAILED\b", stdout))
        error  = len(re.findall(r"\bERROR\b",  stdout))

        # Fallback : ligne de résumé "X passed, Y failed"
        summary = re.search(
            r"(\d+) passed(?:,\s*(\d+) failed)?", stdout
        )
        if summary:
            passed = int(summary.group(1))
            failed = int(summary.group(2) or 0)

        return {
            "passed": passed,
            "failed": failed + error,
            "total":  passed + failed + error,
            "stdout": stdout,
            "stderr": stderr,
            "returncode": result.returncode,
        }

    def _run_pylint(self, workdir: str) -> dict:
        """Lance pylint sur les fichiers Python du projet."""
        py_files = []
        for root, _, files in os.walk(workdir):
            for f in files:
                if f.endswith(".py") and "test" not in f:
                    py_files.append(os.path.join(root, f))

        if not py_files:
            return {"score": 0.0, "output": ""}

        result = subprocess.run(
            ["python", "-m", "pylint", "--output-format=text",
             "--score=yes"] + py_files[:5],  # Limite à 5 fichiers
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=30
        )
        output = result.stdout + result.stderr

        # Parse le score "Your code has been rated at X.XX/10"
        match = re.search(r"rated at ([\d.]+)/10", output)
        score = float(match.group(1)) if match else 0.0
        return {"score": score, "output": output}

    def _run_radon(self, workdir: str) -> dict:
        """Lance radon pour mesurer la complexité cyclomatique."""
        result = subprocess.run(
            ["python", "-m", "radon", "cc", ".", "-a", "-s"],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=30
        )
        output = result.stdout

        # Parse "Average complexity: X (Y)"
        match = re.search(r"Average complexity:\s*([\d.]+)", output)
        avg = float(match.group(1)) if match else 0.0
        return {"avg_complexity": avg, "output": output}

    # ------------------------------------------------------------------
    # Utilitaires
    # ------------------------------------------------------------------

    def _write_files(self, files: dict, directory: str):
        """Écrit les fichiers générés dans un répertoire."""
        for filepath, content in files.items():
            if filepath.startswith("_"):
                continue
            if not isinstance(content, str):
                continue
            # Nettoie les backticks markdown que le LLM insère parfois
            content = self._strip_markdown_fences(content)
            full_path = os.path.join(directory, filepath)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)

    def _strip_markdown_fences(self, content: str) -> str:
        """Supprime les balises ```python ... ``` du contenu."""
        import re
        content = re.sub(r'^```(?:python)?\n', '', content.strip())
        content = re.sub(r'\n```$', '', content)
        return content

    def save_output(self, files: dict, output_dir: str):
        """Sauvegarde les fichiers finaux dans le répertoire de sortie."""
        os.makedirs(output_dir, exist_ok=True)
        self._write_files(files, output_dir)
        print(f"[Module5] Fichiers finaux sauvegardés dans : {output_dir}")

    def _check_python_syntax(self, workdir: str) -> dict:
        """Vérifie que tous les fichiers .py contiennent du vrai Python."""
        import ast
        errors = []
        for root, _, files in os.walk(workdir):
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(root, f)
                try:
                    with open(path, "r", encoding="utf-8") as fp:
                        source = fp.read()
                    if len(source.strip()) < 10:
                        errors.append(f"{f}: fichier vide ou trop court")
                        continue
                    ast.parse(source)
                except SyntaxError as e:
                    errors.append(f"{f}: SyntaxError ligne {e.lineno}: {e.msg}")
                except Exception as e:
                    errors.append(f"{f}: {e}")
        return {
            "ok": len(errors) == 0,
            "errors": errors,
            "stderr": "\n".join(errors),
            "stdout": "",
        }
