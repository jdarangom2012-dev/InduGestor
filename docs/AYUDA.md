# Ayuda en línea y logo de la empresa

## Ayuda: una sola fuente de textos

Todos los textos de ayuda están en `frontend/src/help/`. La aplicación los muestra y el manual del usuario se arma con ellos; no se escriben en otro lugar.

| Archivo | Qué contiene | Clave |
| --- | --- | --- |
| `pantallas.json` | Para qué sirve cada pantalla | Ruta |
| `campos.json` | Campos y filtros | Prefijo de ruta (o `*`) y etiqueta visible |
| `acciones.json` | Botones | Prefijo de ruta (o `*`) y texto visible |

Se usa el texto con el prefijo de ruta más largo y, si no hay, el de `*`. La etiqueta se compara sin el asterisco de obligatorio, sin paréntesis finales como «(kg)» y sin número final.

### Dónde la ve el usuario

- **Al pasar el mouse** por un campo, un filtro o un botón, o al llegar con el teclado: qué es y para qué sirve. `Esc` lo oculta.
- **F1** o el botón «?»: la ayuda de donde está el usuario. Muestra la pantalla, los campos del formulario abierto, el campo con el foco y una búsqueda en toda la ayuda. En pantallas táctiles se usa el botón «?».

### Regla al cambiar la aplicación

Quien agregue o cambie una pantalla, un campo o un botón actualiza estos archivos en el mismo cambio. `frontend/src/help/coverage.test.ts` falla en la CI si una pantalla, un campo, un filtro o un botón no tiene texto. No ve los textos que se arman al ejecutar, como «Nuevo {tipo}», ni los enlaces: esos se revisan a mano.

Las pantallas de Jazzmin no usan estos archivos: su ayuda es el texto bajo cada campo, en el `admin.py` de cada módulo.

## Crear una empresa, sus sedes y su administrador

Solo el superusuario puede hacerlo.

1. Entra a la administración (Jazzmin), abre **Organización › Empresas** y elige **Añadir empresa**.
2. Escribe el código, el nombre comercial, la razón social y la identificación tributaria. El país y la zona horaria ya vienen con los de Colombia.
3. Si tienes el logo, cárgalo en la pestaña **Logo (opcional)**. También se puede cargar después.
4. Guarda. La empresa ya aparece en la aplicación; ahí se modifican sus datos.
5. En **Organización › Sedes › Añadir sede**, elige la empresa y escribe el código, el nombre y la ciudad. Si dejas vacíos el país y la zona horaria, se toman los de la empresa.
6. En **Usuarios y acceso › Usuarios › Añadir usuario**, crea el administrador de planta. En la pestaña **Asignar empresa y rol** elige el rol y la empresa.
   - Si la planta aún no existe, deja **Planta** vacía: el usuario administra toda la empresa y puede crear su planta en la aplicación.
   - Si solo debe administrar una planta, créala antes y elígela.

| Quién | Qué crea |
| --- | --- |
| Superusuario | Empresas, sedes, plantas y los usuarios con el rol Administrador de planta |
| Administrador de planta con toda la empresa | Plantas, áreas, líneas y turnos |
| Administrador de una planta | Áreas, líneas y turnos de su planta |
| Administrador corporativo | Plantas, áreas, líneas, turnos y los demás usuarios |

Aplica las mismas reglas y la misma auditoría que «Nueva empresa» y «Nueva sede» en la aplicación, que siguen disponibles para el superusuario.

## Logo de la empresa

1. Entra a la administración (Jazzmin) y abre **Organización › Empresas**.
2. Abre la empresa. En la pestaña **Logo**, elige el archivo en «Logo nuevo» y guarda.
3. En la aplicación, el logo aparece en el menú y en el resumen cuando esa empresa está activa, y en el detalle de la empresa.

Acepta PNG o JPG de hasta 2 MB y entre 32 y 5000 px por lado. «Quitar el logo actual» lo elimina. Lo cambian el superusuario y quien tenga el permiso de administrar esa empresa y entrada al panel; queda en la auditoría.

La imagen se guarda en PostgreSQL tal como se cargó, así que entra en los respaldos y no necesita un volumen de archivos.
