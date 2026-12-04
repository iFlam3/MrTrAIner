-- Catálogo de ejercicios. Dueño: etl-catalog-service. Idempotente: se aplica en cada ejecución.
CREATE EXTENSION IF NOT EXISTS vector;

-- megaGymDataset.csv (Kaggle) tras limpieza.
CREATE TABLE IF NOT EXISTS kaggle_exercise (
    id          integer PRIMARY KEY,  -- índice de fila del CSV
    title       text    NOT NULL,
    description text,
    type        text    NOT NULL,     -- Strength, Stretching, Plyometrics...
    body_part   text    NOT NULL,
    equipment   text,                 -- 'None' en el CSV -> NULL
    level       text    NOT NULL,     -- Beginner, Intermediate, Expert
    rating      real,                 -- '' y 0.0 (sin calificar) -> NULL
    rating_desc text
);

-- exercises.json tras validar contra exercises.schema.json y limpiar.
-- ponytail: sin índices (ni HNSW ni btree): ~1.3k filas = scan exacto en ms. Añadir HNSW si pasa de ~100k.
CREATE TABLE IF NOT EXISTS exercise (
    id                text        PRIMARY KEY,  -- "0001"
    name              text        NOT NULL,
    body_part         text        NOT NULL,
    equipment         text        NOT NULL,
    target            text        NOT NULL,     -- músculo objetivo: filtro de sustitutos
    muscle_group      text        NOT NULL,
    secondary_muscles text[]      NOT NULL,
    instructions      jsonb       NOT NULL,     -- {"es": "...", "en": "...", ...} (10 idiomas)
    instruction_steps jsonb       NOT NULL,     -- {"es": ["paso 1", ...], ...}
    gif_key           text        NOT NULL,     -- clave del objeto en el bucket de media
    image_key         text        NOT NULL,
    media_id          text        NOT NULL,
    attribution       text        NOT NULL,     -- "© Gym visual": obligatoria junto a la media
    source_created_at timestamptz NOT NULL,
    embedding         vector(768) NOT NULL,     -- jina-embeddings-v2-base-es de instructions->>'es'
    kaggle_id         integer     REFERENCES kaggle_exercise (id)
);

-- Linaje: una fila por carga completada.
CREATE TABLE IF NOT EXISTS etl_run (
    id               bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_hash      text        NOT NULL,  -- sha256 de JSON + schema + CSV + modelo
    embedding_model  text        NOT NULL,
    records_valid    integer     NOT NULL,
    records_rejected integer     NOT NULL,
    rejects          jsonb       NOT NULL,  -- [{"index": 7, "id": "0008", "errors": ["..."]}]
    kaggle_rows      integer     NOT NULL,
    kaggle_matched   integer     NOT NULL,
    media_uploaded   integer     NOT NULL,
    started_at       timestamptz NOT NULL,
    finished_at      timestamptz NOT NULL DEFAULT clock_timestamp()  -- now() = inicio de la transacción
);
