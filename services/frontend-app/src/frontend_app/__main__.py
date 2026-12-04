"""python -m frontend_app [opciones de streamlit run]: arranca la interfaz con la configuración de .streamlit/ del
directorio de trabajo."""

import sys
from importlib.resources import files

from streamlit.web import cli

sys.argv = ["streamlit", "run", str(files("frontend_app").joinpath("app.py")), *sys.argv[1:]]
sys.exit(cli.main())
