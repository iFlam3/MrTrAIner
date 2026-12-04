# MrTrAIner

Entrenador de gimnasio en tiempo real con la webcam. Detecta el ejercicio, cuenta las repeticiones, mide la técnica
por los ángulos de las articulaciones, avisa cuando la fatiga rompe la serie y propone alternativas con tu material.

Visión por computador (MediaPipe Pose), ingeniería de datos (ETL con embeddings en pgvector) y microservicios
(WebSocket, Redis Streams, FastAPI, Streamlit), todo con `docker compose up`.

## Cómo funciona

```mermaid
flowchart LR
    B["Navegador<br/>cámara + esqueleto"] -- "frames JPEG · WebSocket" --> P["pose-ml<br/>MediaPipe, ángulos, repeticiones"]
    P -- "una entrada por repetición<br/>Redis Stream mrtrainer:reps" --> C["workout-coach<br/>series, fatiga, sustitutos"]
    C --> DB[("Postgres + pgvector")]
    E["etl-catalog<br/>(una vez)"] --> DB
    E --> M[("MinIO<br/>GIFs, fotos opt-in")]
    F["frontend-app<br/>Streamlit"] -- HTTP --> C
    F --> M
    F -- "página" --> B
```

- La imagen va del navegador a pose-ml en local; Streamlit no toca los frames. De cada repetición solo se guardan
  ángulos, duración y errores.
- La fatiga es una degradación sostenida dentro de la serie: las 2 últimas repeticiones contra la mediana de las 3
  primeras (recorrido −20 %, duración +25 % o errores tras empezar bien).
- Las alternativas salen del catálogo: mismo músculo, mismo patrón de movimiento primero y luego cercanía de embeddings
  de las instrucciones en español.

| Servicio | Qué hace | Puerto local |
|---|---|---|
| frontend-app | Cámara con el esqueleto y el transportador, GIF y pasos del ejercicio, gráficas de la serie | 8501 |
| pose-ml | WebSocket `/ws`: keypoints, ángulos, ejercicio y cada repetición con su veredicto | 8001 |
| workout-coach | API (`/docs`): sesiones, series con fatiga, fichas y sustitutos del catálogo | 8002 |
| etl-catalog | Valida y carga el catálogo (1324 ejercicios), sus embeddings y los GIFs en MinIO; termina | — |
| Postgres + pgvector | Catálogo y repeticiones | 5433 |
| Redis | Stream de repeticiones | 6379 |
| MinIO (fork pgsty/silo) | GIFs del catálogo y fotos de errores | 9000, consola 9001 |

## Arrancar

Requisitos: Docker Desktop (o Docker Engine con compose) con al menos 8 GB de RAM asignados, Git y conexión a
internet en el primer build. Puertos libres: 5433, 6379, 8001, 8002, 8501, 9000 y 9001 (se cambian en `.env`).

1. Descarga los datos en `data/` (no están en el repositorio), desde la raíz del repo:
   ```
   git clone https://github.com/hasaneyldrm/exercises-dataset.git data/exercises-dataset
   git -C data/exercises-dataset checkout 7455efa
   ```
   El ETL valida el esquema del dataset: con otra versión puede negarse a cargar.

   Descarga el zip de [Gym Exercise Dataset](https://www.kaggle.com/datasets/niharika41298/gym-exercise-data)
   (pide cuenta de Kaggle) y deja `megaGymDataset.csv` en `data/kaggle-gym-exercise/megaGymDataset.csv`.
2. Copia `.env.example` a `.env` y cambia las contraseñas (`MINIO_ROOT_PASSWORD`, mínimo 8 caracteres).
3. `docker compose up --build`. El primer arranque tarda: baja los modelos de embeddings y de pose, y el ETL calcula
   los embeddings del catálogo (unos 4 minutos con 6 CPU). Los siguientes arranques tardan segundos.
4. Abre http://localhost:8501, ponte de perfil con el cuerpo entero a la vista y pulsa Empezar.

La cámara va de perfil: los ángulos se miden en 2D sobre la imagen. Ejercicios: sentadilla, zancada, flexión, curl de
bíceps y press de hombros.

## Tests

Cada servicio tiene los suyos:

```
cd services/<servicio>
uv run pytest
```

Los de integración se saltan solos si no encuentran la pila: con `docker compose up` en marcha, exporta las variables
de conexión (`PG*`, `REDIS_URL`, `REDIS_PASSWORD`, `AWS_ENDPOINT_URL_S3` y credenciales de MinIO) y corren contra los
servicios reales.

## Privacidad

- Las fotos de las repeticiones con errores son opt-in: una tira de 4 fotos con el esqueleto, en un bucket privado de
  MinIO que las borra a los 30 días, y un botón para borrarlas antes.
- Todos los puertos se publican solo en `127.0.0.1`. Telemetría de Streamlit, onnxruntime y Hugging Face desactivada.

## Datos y licencias

- Textos del catálogo: [exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset), MIT.
- GIFs y miniaturas: © Gym visual — https://gymvisual.com/. No se redistribuyen aquí; la interfaz los muestra a su
  tamaño (180 px) con la atribución al lado.
- Modelo [MediaPipe Pose Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker), Apache-2.0,
  descargado en el build con su hash verificado.
- Embeddings [jina-embeddings-v2-base-es](https://huggingface.co/jinaai/jina-embeddings-v2-base-es), Apache-2.0.
