"""Nodos del addon automations.

Un nodo por archivo, y cada archivo se registra solo al importarse. Esta lista
la compone el manifest (`node_modules` en `manifest.py`), no este módulo: el
loader importa lo que el manifest declara y un módulo roto deja el resto del
addon en pie.

Para añadir un nodo: un archivo aquí, un `ClassVar` por propiedad, y la
inscripción al final.

    NODE = MiNodo()
    register_node(NODE.type, NODE, NODE.definition(), replace=True)
"""
