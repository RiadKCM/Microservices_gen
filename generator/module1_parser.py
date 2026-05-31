"""
Module 1 — PRD Parser
Entrée  : texte libre décrivant les besoins métier (PRD)
Sortie  : manifest JSON  {entities, endpoints, relations}
"""

import json
import re
from .llm_client import LLMClient, LLMResponse

# ------------------------------------------------------------------
# Prompt système
# ------------------------------------------------------------------

SYSTEM_PROMPT = """Tu es un expert en analyse des besoins logiciels et
en architecture microservices. Tu dois extraire des informations
structurées depuis un document de besoins (PRD) et les retourner
UNIQUEMENT en JSON valide, sans texte supplémentaire."""

# ------------------------------------------------------------------
# Prompt principal avec few-shot
# ------------------------------------------------------------------

FEW_SHOT_EXAMPLE = """
=== EXEMPLE ===
PRD : "L'application gère des utilisateurs et des articles de blog.
Un utilisateur a un nom, un email et un mot de passe.
Un article a un titre, un contenu, une date de publication et
appartient à un utilisateur."

RÉPONSE JSON :
{
  "service_name": "blog_service",
  "description": "Service de gestion d'utilisateurs et d'articles de blog",
  "entities": [
    {
      "name": "User",
      "attributes": [
        {"name": "id",       "type": "integer", "required": true, "primary_key": true},
        {"name": "name",     "type": "string",  "required": true},
        {"name": "email",    "type": "string",  "required": true, "unique": true},
        {"name": "password", "type": "string",  "required": true}
      ]
    },
    {
      "name": "Article",
      "attributes": [
        {"name": "id",           "type": "integer",  "required": true, "primary_key": true},
        {"name": "title",        "type": "string",   "required": true},
        {"name": "content",      "type": "text",     "required": true},
        {"name": "published_at", "type": "datetime", "required": false},
        {"name": "user_id",      "type": "integer",  "required": true, "foreign_key": "User.id"}
      ]
    }
  ],
  "endpoints": [
    {"method": "POST",   "path": "/users",           "description": "Créer un utilisateur",    "entity": "User",    "operation": "create"},
    {"method": "GET",    "path": "/users",           "description": "Lister les utilisateurs", "entity": "User",    "operation": "list"},
    {"method": "GET",    "path": "/users/{id}",      "description": "Obtenir un utilisateur",  "entity": "User",    "operation": "read"},
    {"method": "PUT",    "path": "/users/{id}",      "description": "Modifier un utilisateur", "entity": "User",    "operation": "update"},
    {"method": "DELETE", "path": "/users/{id}",      "description": "Supprimer un utilisateur","entity": "User",    "operation": "delete"},
    {"method": "POST",   "path": "/articles",        "description": "Créer un article",        "entity": "Article", "operation": "create"},
    {"method": "GET",    "path": "/articles",        "description": "Lister les articles",     "entity": "Article", "operation": "list"},
    {"method": "GET",    "path": "/articles/{id}",   "description": "Obtenir un article",      "entity": "Article", "operation": "read"},
    {"method": "PUT",    "path": "/articles/{id}",   "description": "Modifier un article",     "entity": "Article", "operation": "update"},
    {"method": "DELETE", "path": "/articles/{id}",   "description": "Supprimer un article",    "entity": "Article", "operation": "delete"}
  ],
  "relations": [
    {"from": "Article", "to": "User", "type": "many_to_one", "field": "user_id"}
  ],
  "auth": "jwt"
}
=== FIN EXEMPLE ===
"""

EXTRACTION_PROMPT = """{few_shot}

Maintenant, analyse ce PRD et retourne le JSON structuré correspondant.
Respecte exactement le même format que l'exemple.
Génère des endpoints CRUD complets pour chaque entité.
N'inclus AUCUN texte en dehors du JSON.

PRD À ANALYSER :
\"\"\"
{prd_text}
\"\"\"
"""


# ------------------------------------------------------------------
# Classe principale
# ------------------------------------------------------------------

class PRDParser:
    """Module 1 : Analyse un PRD et retourne un manifest JSON."""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    def parse(self, prd_text: str) -> dict:
        """
        Analyse le PRD et retourne le manifest.
        Lève ValueError si le JSON est invalide après 2 tentatives.
        """
        prompt = EXTRACTION_PROMPT.format(
            few_shot=FEW_SHOT_EXAMPLE,
            prd_text=prd_text.strip()
        )

        for attempt in range(2):
            response = self.llm.complete(prompt, system=SYSTEM_PROMPT)
            try:
                manifest = self.llm.extract_json(response)
                self._validate_manifest(manifest)
                manifest["_meta"] = {
                    "input_tokens":  response.input_tokens,
                    "output_tokens": response.output_tokens,
                    "latency_s":     response.latency_s,
                    "model":         response.model,
                }
                return manifest
            except (json.JSONDecodeError, ValueError) as exc:
                if attempt == 0:
                    print(f"[Module1] Tentative 1 échouée ({exc}), retry…")
                    # Correction : on redemande en précisant l'erreur
                    prompt = (
                        f"Ta réponse précédente n'était pas du JSON valide.\n"
                        f"Erreur : {exc}\n\n"
                        f"Retourne UNIQUEMENT le JSON, sans texte autour.\n\n"
                        f"PRD original :\n{prd_text}"
                    )
                else:
                    raise ValueError(
                        f"[Module1] Impossible de parser le JSON : {exc}"
                    )

    def _validate_manifest(self, manifest: dict):
        """Vérifie que le manifest contient les clés minimales."""
        required = ["service_name", "entities", "endpoints"]
        for key in required:
            if key not in manifest:
                raise ValueError(
                    f"Clé manquante dans le manifest : '{key}'"
                )
        if not manifest["entities"]:
            raise ValueError("La liste des entités est vide.")
        if not manifest["endpoints"]:
            raise ValueError("La liste des endpoints est vide.")

    def summary(self, manifest: dict) -> str:
        """Affiche un résumé lisible du manifest."""
        lines = [
            f"Service   : {manifest.get('service_name', '?')}",
            f"Entités   : {[e['name'] for e in manifest['entities']]}",
            f"Endpoints : {len(manifest['endpoints'])} routes",
            f"Relations : {len(manifest.get('relations', []))} liaisons",
            f"Auth      : {manifest.get('auth', 'none')}",
        ]
        return "\n".join(lines)
