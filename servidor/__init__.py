# -*- coding: utf-8 -*-
"""
servidor/__init__.py — Monta o aplicativo Flask juntando as peças.

criar_app() é chamado pelo app.py da raiz. As telas ficam em telas/
(uma por função) e os arquivos do navegador em static/ (css/js/img).
"""
import os

from flask import Flask

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def criar_app():
    app = Flask(
        __name__,
        template_folder=os.path.join(RAIZ, "telas"),
        static_folder=os.path.join(RAIZ, "static"),
        static_url_path="/static",
    )
    # Limite de upload (foto de perfil pequena); acima disso, erro 413.
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

    from . import salas_salvas
    from .admin import admin_api
    from .rotas_api import api
    from .rotas_paginas import paginas
    app.register_blueprint(paginas)
    app.register_blueprint(api)
    app.register_blueprint(admin_api)
    # Salas/mesas salvas no banco voltam na subida e são salvas a
    # cada mudança: deploy/reinício não apaga mais as salas.
    salas_salvas.registrar(app)

    @app.after_request
    def sem_cache_velho(resp):
        # HTML/JS/CSS sempre revalidam: deploy novo aparece no
        # aparelho sem ficar preso no cache (correção 29/12/2026).
        tipo = resp.content_type or ""
        if any(t in tipo for t in ("text/html", "javascript", "text/css")):
            resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return resp

    return app
