# Sistema visual de InduGestor

## Personalidad

Moderno, confiable, industrial y amable. La interfaz debe priorizar lectura rápida, operación prolongada y claridad en ambientes de planta. Se evita la apariencia futurista exagerada y el uso decorativo de colores de alarma.

## Tipografía

- Inter Variable: interfaz, tablas, formularios y textos.
- JetBrains Mono Variable: direcciones PLC, códigos, lotes, valores técnicos y logs.
- Pesos principales: 400 cuerpo, 500 controles, 600 encabezados, 700 métricas destacadas.
- Tamaño mínimo normal: 14 px; recomendado en terminal: 16 px.
- No usar mayúsculas sostenidas para botones o párrafos.
- Las fuentes se empaquetan localmente; no usar Google Fonts ni CDN.

## Paleta

| Token | Color | Uso |
| --- | --- | --- |
| brand-950 | #082F38 | Navegación y fondos oscuros |
| brand-900 | #123B4A | Títulos, marca y navegación |
| brand-700 | #0B6B69 | Acción secundaria y selección |
| brand-600 | #0E8F87 | Acción principal y foco |
| energy-500 | #F47A24 | Producción activa y acento limitado |
| surface-50 | #F5F7F8 | Fondo general |
| surface-100 | #E9EEF0 | Fondos secundarios |
| ink-900 | #18262D | Texto principal |
| ink-600 | #52636B | Texto secundario |
| success-600 | #218A5A | Éxito o condición normal |
| warning-600 | #B86E00 | Advertencia |
| danger-600 | #C43D4B | Error o acción destructiva |
| info-600 | #2563A6 | Información |

Naranja no significa error ni advertencia. Los estados siempre combinan texto, icono y color.

## Superficies y fondos

- Fondo principal claro y uniforme; no usar fotografías detrás de formularios o tablas.
- Los fondos industriales existentes quedan como material histórico, no como fondo operativo.
- Tarjetas blancas con borde sutil; sombras únicamente para jerarquía.
- Tema claro, oscuro o automático (sigue al sistema), elegido por cada usuario y guardado en el equipo. Los colores se definen como tokens semánticos en `frontend/src/index.css` (`canvas`, `card`, `fg`, `muted`, `accent`, `success`...); los componentes no usan colores fijos.
- Diagramas HMI usan fondos neutros para mantener contraste con alarmas.

## Forma y espaciado

- Cuadrícula base de 4 px.
- Controles de escritorio: mínimo 40 px de alto.
- Controles táctiles: mínimo 48 px de alto y separación suficiente.
- Radios: 8 px controles, 12 px tarjetas, 16 px paneles destacados.
- Sombras suaves; no usar brillo, neón o degradados decorativos.

## Accesibilidad y operación

- Contraste mínimo WCAG AA.
- Foco visible en teclado.
- Ningún estado depende solo del color.
- Tablas con encabezado persistente y números alineados.
- Estados obligatorios: cargando, vacío, error, sin permiso, sin conexión y datos obsoletos.
- Fecha y hora muestran zona horaria cuando exista operación multisede.

## Logo

El concepto seleccionado es la propuesta 3: monograma geométrico `IG`, aprobado el 12 de diciembre de 2026. Su forma combina identidad, celda industrial y dirección de avance sin depender de chimeneas o engranajes genéricos.

La imagen seleccionada sigue siendo una exploración raster y no debe utilizarse todavía como archivo maestro. La siguiente iteración debe reconstruirla con geometría vectorial y producir:

- Símbolo maestro.
- Composición horizontal con `InduGestor MES`.
- Composición vertical o compacta.
- Versiones a color, monocromática, clara y oscura.
- Favicon y tamaños para aplicación.
- Zona de seguridad, tamaño mínimo y reglas de uso.
- Verificación de lectura en 16, 24, 32 y 48 px.

El refinamiento conservará el azul petróleo, el turquesa y un acento naranja limitado. La palabra `MES` no debe dominar el nombre del producto.


### Archivos vectoriales v2 (13 de diciembre de 2026)

Reconstrucción vectorial del monograma en `frontend/public/brand/`. Los textos están convertidos a trazos (Inter 700 y 600), así que no dependen de fuentes instaladas.

| Archivo | Uso |
| --- | --- |
| `indugestor-mark.svg` | Símbolo a color sobre fondo claro |
| `indugestor-mark-inverse.svg` | Símbolo sobre fondos oscuros (barra lateral, terminal HMI) |
| `indugestor-mark-mono.svg` / `-mono-white.svg` | Impresión a una tinta, grabado, sellos |
| `indugestor-logo.svg` / `-inverse.svg` | Composición horizontal |
| `indugestor-logo-mono.svg` / `-mono-white.svg` | Horizontal a una tinta |
| `indugestor-logo-stacked.svg` / `-inverse.svg` | Composición vertical |
| `favicon.svg`, `/favicon.ico` | Dibujo simplificado en retícula de 32 px para 16-32 px |
| `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png` | Iconos de aplicación (`/site.webmanifest`) |

Reglas:

- Retícula del símbolo: 96 unidades; separación entre piezas de 4 unidades.
- Zona de seguridad: igual al ancho de la barra `I` (18 unidades) alrededor del símbolo o del logo.
- Tamaño mínimo: símbolo de 16 px (usar `favicon.svg`); logo horizontal de 120 px de ancho.
- Por debajo de 48 px usar el dibujo simplificado del favicon.
- Sobre fondos `brand-900`/`brand-950` usar siempre la versión `inverse`; la versión a color no tiene contraste allí.
- No deformar, rotar, cambiar colores ni añadir sombras o degradados.
- Vista previa de todas las variantes: `Logos/hoja-de-marca-v2.png`.

## Formularios

Componentes en `frontend/src/components/form/Form.tsx` (`FormSection`, `Field`, `TextInput`, `Select`, `TextArea`, `Switch`, `FormActions`, `Button`).

- Móvil: una columna, controles a todo el ancho y botones apilados (acción principal arriba).
- Desde 640 px: rejilla de 6 columnas; cada `Field` indica su ancho con `span` (2, 3, 4 o 6).
- Desde 1024 px: título y descripción de la sección a la izquierda, campos a la derecha.
- Texto de 16 px en móvil (evita el zoom de iOS) y controles de 48 px en pantallas táctiles.
- Etiqueta visible siempre; obligatorios con `*`, opcionales marcados «(opcional)».
- Errores con texto e icono, `aria-invalid` y `aria-describedby`; al enviar, el foco va al primer campo con error.
- Bordes de campo con contraste mínimo de 3:1 en ambos temas.
