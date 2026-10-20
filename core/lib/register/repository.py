from abc import ABC

class Repository(ABC):
    """
    Clase base para todos los repositorios de acceso a datos.

    Un repository es la UNICA capa que toca la base de datos. Devuelve
    schemas Pydantic (o None cuando no encuentra el registro) y nunca
    lanza excepciones de negocio: esa decision es potestad del service.

    Reglas:
    - NUNCA escribas SQL ni uses model helpers fuera de un repository.
    - NUNCA lances excepciones de negocio desde aqui; devuelve None.
    - NUNCA dejes escapar un ORM model; la API publica es solo schemas.
    - El metodo inyecta la sesion con ``db: AsyncSession = Depends(get_async_db)``.
    """

    def __init__(self) -> None:
        pass