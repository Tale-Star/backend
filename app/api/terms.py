"""Public, versioned terms for the API and adult review of generated content."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/legal", tags=["Legal"])


class TermsSection(BaseModel):
    title: str
    content: str


class TermsResponse(BaseModel):
    version: str
    effective_date: str
    language: str
    sections: list[TermsSection]


TERMS = TermsResponse(
    version="1.1",
    effective_date="2026-10-30",
    language="es",
    sections=[
        TermsSection(
            title="Servicio",
            content=(
                "Tale Star permite a personas adultas crear cuentos y generar imágenes y música "
                "como recursos educativos. La experiencia móvil de realidad aumentada "
                "está prevista "
                "y no forma parte de la aplicación web actual."
            ),
        ),
        TermsSection(
            title="Cuenta y uso autorizado",
            content=(
                "Las cuentas y herramientas de creación están dirigidas a adultos. Proporciona "
                "información correcta, protege tus credenciales y usa solamente materiales cuyos "
                "derechos o autorizaciones poseas. Evita incluir datos personales de menores. "
                "Está prohibido solicitar o distribuir contenido sexual, explotación de menores, "
                "violencia gráfica, maltrato, odio o cualquier contenido ilícito."
            ),
        ),
        TermsSection(
            title="Generación y revisión obligatoria",
            content=(
                "El adulto que solicita, selecciona o comparte contenido es responsable de sus "
                "instrucciones y decisiones de uso, dentro de lo permitido por la ley. Antes de "
                "mostrar, reproducir, publicar o compartir un recurso con menores, debe leer todo "
                "el texto, inspeccionar todas las imágenes y escuchar el audio completo, incluidas "
                "sus letras. Debe evaluar su adecuación a la edad, contexto y necesidades "
                "del menor, "
                "descartar resultados inapropiados, respetar derechos de terceros y mantener "
                "supervisión adulta durante su uso. La revisión debe repetirse tras cada "
                "regeneración."
            ),
        ),
        TermsSection(
            title="Límites de la inteligencia artificial",
            content=(
                "La generación puede fallar o producir contenido incorrecto o inapropiado. Los "
                "prompts, controles automáticos y PIN parental no garantizan la seguridad, "
                "exactitud "
                "ni idoneidad pedagógica del resultado y no sustituyen la revisión del adulto. "
                "La generación no implica aprobación del contenido por Tale Star."
            ),
        ),
        TermsSection(
            title="Responsabilidad y derechos irrenunciables",
            content=(
                "El adulto asume la responsabilidad que legalmente le corresponda por incumplir "
                "estas obligaciones, por el material que aporta y por sus decisiones de mostrar "
                "o compartir contenido. Estas condiciones no excluyen responsabilidades del "
                "proveedor que sean imperativas ni limitan derechos irrenunciables de consumidores "
                "o menores. Ninguna cláusula constituye una exoneración absoluta de Tale Star."
            ),
        ),
        TermsSection(
            title="Biblioteca y disponibilidad",
            content=(
                "La biblioteca conserva referencias a contenido propio; eliminar una referencia no "
                "elimina necesariamente el archivo original. El servicio puede sufrir "
                "interrupciones o cambios. Las nuevas condiciones se identificarán por su "
                "versión y fecha; su mera "
                "publicación no constituye prueba de aceptación individual."
            ),
        ),
    ],
)


@router.get("/terms", response_model=TermsResponse)
def get_terms() -> TermsResponse:
    """Return the terms without requiring a user account."""
    return TERMS.model_copy(deep=True)
