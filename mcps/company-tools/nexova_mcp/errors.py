"""Errores de las tools: un código estable y un mensaje para quien llama.

Viajan como resultado con `isError: true` y este JSON: {"code": "...", "message": "..."}.
Los de autenticación no llegan aquí: son respuestas HTTP 401 y 403 (auth.py).
"""
import json

from fastmcp.exceptions import ToolError

CODES = {
    "insufficient_scope": "El token no tiene el scope que pide esta tool",
    "forbidden": "La persona del token no puede: es de otro departamento, o no se lo permite su rol o su cuenta",
    "validation_error": "Falta un argumento o tiene un valor no permitido",
    "inventory_read_only": "Se ha intentado modificar el inventario",
    "not_found": "No existe ese ticket",
    "invalid_transition": "El ticket no puede pasar a ese estado desde el actual",
    "confirmation_required": "Cerrar ese ticket necesita la confirmación de una persona",
    "rate_limited": "Demasiadas peticiones seguidas",
    "upstream_unavailable": "La API de Nexova no responde",
}


class CodedError(ToolError):
    def __init__(self, code: str, message: str | None = None):
        assert code in CODES
        self.code = code
        super().__init__(json.dumps({"code": code, "message": message or CODES[code]}, ensure_ascii=False))
