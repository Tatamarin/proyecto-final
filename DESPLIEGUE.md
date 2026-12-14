# Publicar SDLC-AI en Render y Neon

Se necesita una cuenta de GitHub con acceso a [Tatamarin/proyecto-final](https://github.com/Tatamarin/proyecto-final), un proyecto de [Neon](https://console.neon.tech/) y un espacio de [Render](https://dashboard.render.com/). Render obtiene el código de GitHub. La conexión con Neon se hace mediante la variable privada `DATABASE_URL`. No hace falta vincular Neon a GitHub ni instalar Netlify.

**Antes de empezar.** Si quieres mostrar los proyectos del informe, deja la base de Neon vacía hasta el paso 4. El primer arranque en Render crea las tablas vacías. Los datos locales se copian por separado.

## 1. Verificar el código en GitHub

Abre [EntreaFinal en GitHub](https://github.com/Tatamarin/proyecto-final/tree/EntreaFinal) y comprueba que ves [render.yaml](https://github.com/Tatamarin/proyecto-final/blob/EntreaFinal/render.yaml) en la raíz. Esa es la rama que debes elegir en Render. Si el archivo ya está en GitHub, puedes pasar directamente a Neon.

En [Actions](https://github.com/Tatamarin/proyecto-final/actions/workflows/pruebas.yml?query=branch%3AEntreaFinal) puedes consultar las pruebas de SQLite y PostgreSQL. Render espera esos controles antes de cada despliegue automático posterior. Mantén las credenciales, el archivo `.env` y las exportaciones de datos fuera del repositorio público.

## 2. Crear PostgreSQL en Neon

1. En [Neon Console](https://console.neon.tech/) selecciona **New project**. Usa el plan **Free**, el nombre `sdlc-ai`, PostgreSQL 16 si está disponible y AWS US East (N. Virginia) para estar cerca de Render.
2. Abre **Connect**. Elige la rama principal, la base vacía y el rol propietario del proyecto. Puedes conservar el nombre de base que ofrece Neon.
3. Desactiva **Connection pooling** y copia la cadena directa completa. Debe empezar por `postgresql://`, usar el dominio `.neon.tech` sin `-pooler` y conservar `sslmode=require`. Si aparece `channel_binding=require`, déjalo. Copia solo la URL, sin el comando psql ni comillas.
4. Guárdala en un gestor de contraseñas. No la pongas en GitHub, capturas o archivos del repositorio. El backend configura psycopg 3, valida el certificado y el nombre del servidor y exige vinculación de canal TLS.

Para el servicio pequeño se utiliza una conexión directa con un grupo de conexiones limitado en SQLAlchemy. Consulta la [conexión de Neon](https://neon.com/docs/connect/connect-from-any-app), [seguridad de la conexión](https://neon.com/docs/connect/connect-securely) y [SQLAlchemy y Alembic](https://neon.com/docs/guides/sqlalchemy).

## 3. Conectar Render al repositorio

1. En [Render Dashboard](https://dashboard.render.com/) selecciona **New → Blueprint**. Vincula GitHub y autoriza a la aplicación de Render únicamente para `Tatamarin/proyecto-final`. Selecciona **Connect** junto al repositorio.
2. Escoge **EntreaFinal**, escribe un nombre para el Blueprint, por ejemplo `sdlc-ai-fidi`, y conserva `render.yaml` en **Blueprint Path**.
3. Introduce los dos secretos del servidor. Pega solo los valores, sin comillas ni el nombre de la variable.

| Variable | Qué colocar |
| --- | --- |
| `DATABASE_URL` | URL directa completa que copiaste en Neon. |
| `AI_API_KEY` | Clave de la API de OpenAI. Puedes usar la que ya tienes en tu archivo local. Usa una clave de proyecto con permisos mínimos para generar contenido. |

El portal abre directamente, sin cuenta ni contraseña. Cualquier visitante puede ver los proyectos, descargar los textos e historiales, crear y editar contenido, registrar decisiones y solicitar generaciones que consumen saldo de OpenAI. Usa únicamente datos que puedan hacerse públicos. El código de revisor que pide el formulario identifica la decisión declarada y no verifica la identidad de quien la registra.

4. Revisa que aparezca **un solo Web Service Free** con región Virginia. Elige **Deploy Blueprint**. No crees otro PostgreSQL en Render. Si el nombre del servicio ya está ocupado, cambia el campo `name` de `render.yaml` por uno disponible y vuelve a publicar el archivo.
5. Cuando el estado sea **Live**, abre la URL HTTPS que muestra Render. El dominio exacto lo asigna Render. El puerto y `RENDER_EXTERNAL_URL` son automáticos. El contenedor ejecuta las migraciones antes de iniciar la API. No necesitas comandos de inicio adicionales.

Para cambiar claves más adelante entra en el servicio, abre **Environment** y guarda los cambios con un nuevo despliegue. Los secretos marcados `sync: false` se solicitan al crear el Blueprint. Mantén el dominio predeterminado de Render. Para un dominio propio habrá que actualizar la comprobación del origen.

Consulta [Render Blueprints](https://render.com/docs/infrastructure-as-code), [integración de GitHub](https://render.com/docs/git-provider) y [variables predeterminadas de Render](https://render.com/docs/environment-variables).

## 4. Migrar los dos proyectos del informe, si se necesitan

Solo la persona responsable debe ejecutar estos comandos. Usa Docker Desktop en el equipo que conserva la base original. Espera al primer despliegue en Render. Antes de registrar proyectos en la aplicación publicada, valida la copia desde la raíz del repositorio en una terminal PowerShell interactiva.

```powershell
docker compose build backend
docker compose up -d --wait db
docker compose run --rm --no-deps backend python -m scripts.migrate_fidi
```

Pega la misma URL directa de Neon cuando la terminal la solicite. La entrada queda oculta. El comando comprueba la evidencia, las versiones de Alembic y que el destino esté vacío. La validación termina sin escribir.

Para guardar la copia después de validar, ejecuta la siguiente orden e introduce de nuevo la URL en la entrada oculta.

```powershell
docker compose run --rm --no-deps backend python -m scripts.migrate_fidi --apply
```

La transacción conserva los proyectos 3 y 4, las necesidades 4 y 5, las versiones de instrucciones, las seis ejecuciones, los cuatro requisitos, seis criterios, 16 casos, 37 pasos, 18 vínculos y las decisiones registradas. La aplicación conserva los identificadores que usan los anexos. La herramienta compara el resultado y revierte la operación ante una discrepancia. La base local se consulta en modo de solo lectura. No se llama a OpenAI.

Si Neon ya contiene datos, el comando se detiene. No borres nada. Revisa el destino y, si corresponde, usa una nueva base vacía y actualiza la conexión de Render antes de repetir la validación. Las dos bases son independientes después de la copia.

## 5. Verificar el servicio antes de compartirlo

| Comprobación | Resultado esperado |
| --- | --- |
| Abrir la URL pública en una ventana privada | Se abre el portal directamente. |
| Abrir `/livez` | Devuelve `{"status":"ok"}` sin consultar Neon. |
| Abrir `/health` | Devuelve `{"status":"ok"}` tras comprobar PostgreSQL. |
| Consultar `/api/runtime` | Modo `live` y modelo `gpt-4o-mini`. No consume OpenAI. |
| Abrir `/?proyecto=3&necesidad=4` tras migrar | Portal de afiliados y 12 casos. |
| Abrir `/?proyecto=4&necesidad=5&vista=matriz` tras migrar | Aula virtual, tres criterios y cuatro casos. |
| Abrir `/demo/anexos.html#G` tras migrar | Mediciones de las seis llamadas documentadas. |
| Abrir la matriz o descargar JSON desde una ventana privada | La consulta y la exportación funcionan directamente. |

Comparte la dirección pública que muestra Render. Los vínculos antiguos que empiezan por `http://localhost:8000` apuntan al computador que los abre. Sustituye ese prefijo por la URL de Render cuando distribuyas enlaces externos.

## Límites y operación

- El plan [Render Free](https://render.com/docs/free) puede entrar en reposo tras 15 minutos sin tráfico y tardar aproximadamente un minuto en reactivarse. Abre la aplicación antes de la sustentación. Revisa las cuotas de [Neon Free](https://neon.com/pricing) y Render. Esta configuración está pensada para evaluación académica con una instancia y un proceso.
- OpenAI [cobra por consumo](https://developers.openai.com/api/docs/models/gpt-4o-mini). El despliegue limita las generaciones a 20 por día UTC en total, incluidos los errores y las ejecuciones importadas de esa fecha. Cada generación reserva una llamada, con hasta 4096 tokens de salida. La aplicación no reintenta automáticamente en producción. El contador no es un límite monetario. Para bloquear llamadas cambia `AI_DAILY_LIMIT` a `"0"` en el Blueprint y publica el cambio. La consulta de resultados y la exportación siguen disponibles.
- El servidor comprueba el dominio y el origen de las solicitudes de escritura. La documentación interactiva de la API solo está activa en local. No envíes datos personales ni confidenciales a esta instancia pública.
- Si el despliegue falla, revisa los registros de Render sin compartir secretos. Para errores de conexión verifica que la URL sea directa y esté completa. Si el acceso devuelve 403, abre el dominio HTTPS de Render directamente. Si devuelve 429, revisa si se alcanzó la cuota diaria del portal o un límite del proveedor.
- Guarda una copia local del material original. La exportación JSON del portal sirve para revisión y evidencia. Para recuperar toda la base conserva además una copia de seguridad de PostgreSQL.
