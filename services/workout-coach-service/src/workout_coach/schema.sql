-- Serie temporal de métricas biomecánicas: una fila por repetición. Dueño: workout-coach-service.
-- Idempotente: se aplica en cada arranque.
-- ponytail: sin más índice que la clave primaria, que ya sirve a las consultas por sesión. Listar sesiones recorre
-- la tabla entera: añadir un índice BRIN en ts si llega a millones de filas.
CREATE TABLE IF NOT EXISTS rep (
    session_id text             NOT NULL,  -- sesión de pose-ml (una conexión WebSocket)
    exercise   text             NOT NULL,  -- ejercicio de pose-ml: squat, lunge, pushup, curl, press
    n          integer          NOT NULL,  -- nº de repetición del ejercicio en la sesión
    set_no     integer          NOT NULL,  -- serie del ejercicio en la sesión: otra tras un descanso
    ts         timestamptz      NOT NULL,  -- fin de la repetición
    label      text             NOT NULL,  -- nombre en español
    duration_s double precision NOT NULL,
    valid      boolean          NOT NULL,
    faults     text[]           NOT NULL,  -- errores técnicos que detectó pose-ml
    rom        double precision NOT NULL,  -- grados que recorre el ángulo principal
    stats      jsonb            NOT NULL,  -- {"primary": [mín, máx], "knee_l": [mín, máx], ...}
    fatigue    text[]           NOT NULL,  -- señales de fatiga al llegar esta repetición
    PRIMARY KEY (session_id, exercise, n)
);
