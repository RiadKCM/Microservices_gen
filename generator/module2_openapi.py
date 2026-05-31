"""
Module 2 — Générateur OpenAPI
Entrée  : manifest JSON (sortie du Module 1)
Sortie  : contenu YAML (OpenAPI 3.1) + validation
"""

import json
import yaml
from .llm_client import LLMClient, LLMResponse

# ------------------------------------------------------------------
# Prompts
# ------------------------------------------------------------------

SYSTEM_PROMPT = """Tu es un expert en spécification OpenAPI 3.1.
Tu génères des fichiers openapi.yaml complets, valides et prêts à
l'emploi. Tu respectes strictement le standard OpenAPI 3.1.0.
Retourne UNIQUEMENT le YAML, sans texte avant ou après."""

OPENAPI_PROMPT = """Génère une spécification OpenAPI 3.1.0 complète
au format YAML pour le service décrit par ce manifest JSON :

{manifest_json}

Contraintes obligatoires :
1. openapi: "3.1.0"
2. Schémas complets pour chaque entité (properties, required, types)
3. Endpoints CRUD pour chaque entité du manifest
4. Réponses HTTP : 200, 201, 400, 404, 422, 500
5. Authentification Bearer JWT (securitySchemes + security global)
6. Tags par entité
7. Descriptions en français
8. Format des IDs : integer
9. Pagination (limit/offset) sur les endpoints GET liste
10. Retourne UNIQUEMENT le YAML, rien d'autre.
"""

FIX_PROMPT = """La spécification OpenAPI suivante contient des erreurs :

ERREURS :
{errors}

YAML ACTUEL :
{yaml_content}

Corrige UNIQUEMENT les erreurs indiquées et retourne le YAML complet corrigé.
Ne retourne QUE le YAML, sans texte avant ou après.
"""


# ------------------------------------------------------------------
# Classe principalef
# ------------------------------------------------------------------

class OpenAPIGenerator:
    """Module 2 : Génère un fichier openapi.yaml depuis un manifest."""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    def generate(self, manifest: dict) -> dict:
        """
        Génère et valide la spécification OpenAPI.
        Retourne {yaml_str, validation_errors, meta}
        """
        # Nettoyage du manifest (on retire les métadonnées internes)
        clean_manifest = {k: v for k, v in manifest.items()
                          if not k.startswith("_")}

        prompt = OPENAPI_PROMPT.format(
            manifest_json=json.dumps(clean_manifest, indent=2,
                                     ensure_ascii=False)
        )

        response = self.llm.complete(prompt, system=SYSTEM_PROMPT)
        yaml_str = self.llm.extract_yaml(response)
        yaml_str = self._fix_response_codes(yaml_str)

        # Validation et correction si nécessaire

        # Validation et correction si nécessaire
        errors = self._validate(yaml_str)
        if errors:
            yaml_str = self._fix(yaml_str, errors)
            errors_after = self._validate(yaml_str)
        else:
            errors_after = []

        return {
            "yaml_str":          yaml_str,
            "validation_errors": errors_after,
            "valid":             len(errors_after) == 0,
            "_meta": {
                "input_tokens":  response.input_tokens,
                "output_tokens": response.output_tokens,
                "latency_s":     response.latency_s,
                "model":         response.model,
            }
        }

    def _validate(self, yaml_str: str) -> list:
        """Valide le YAML avec openapi-spec-validator. Retourne la liste d'erreurs."""
        try:
            from openapi_spec_validator import validate
            from openapi_spec_validator.readers import read_from_filename
            import tempfile, os

            # Écriture dans un fichier temporaire
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".yaml", delete=False, encoding="utf-8"
            ) as f:
                f.write(yaml_str)
                tmp_path = f.name

            try:
                spec_dict = yaml.safe_load(yaml_str)
                validate(spec_dict)
                return []
            except Exception as exc:
                return [str(exc)]
            finally:
                os.unlink(tmp_path)

        except ImportError:
            # openapi-spec-validator non installé : validation basique
            return self._basic_validate(yaml_str)

    def _basic_validate(self, yaml_str: str) -> list:
        """Validation minimale sans la bibliothèque dédiée."""
        errors = []
        try:
            spec = yaml.safe_load(yaml_str)
        except yaml.YAMLError as exc:
            return [f"YAML invalide : {exc}"]

        if not isinstance(spec, dict):
            errors.append("Le document n'est pas un objet YAML.")
        else:
            for key in ["openapi", "info", "paths"]:
                if key not in spec:
                    errors.append(f"Clé obligatoire manquante : '{key}'")
            if "openapi" in spec and not spec["openapi"].startswith("3."):
                errors.append("Version OpenAPI doit être 3.x")
        return errors

    def _fix(self, yaml_str: str, errors: list) -> str:
        """Demande au LLM de corriger les erreurs de validation."""
        prompt = FIX_PROMPT.format(
            errors="\n".join(f"- {e}" for e in errors),
            yaml_content=yaml_str
        )
        response = self.llm.complete(prompt, system=SYSTEM_PROMPT)
        return self.llm.extract_yaml(response)

    def save(self, yaml_str: str, output_path: str):
        """Sauvegarde le fichier openapi.yaml."""
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(yaml_str)
        print(f"[Module2] openapi.yaml sauvegardé → {output_path}")

    def _fix_response_codes(self, yaml_str: str) -> str:
        """Met les codes HTTP entre guillemets (requis OpenAPI 3.1)."""
        import re
        # Remplace 200:, 201:, 400:, etc. par '200':, '201':, etc.
        yaml_str = re.sub(
            r'^(\s+)(2\d\d|3\d\d|4\d\d|5\d\d):',
            r"\1'\2':",
            yaml_str,
            flags=re.MULTILINE
        )
        return yaml_str
