# Python

Siempre que crees o modifiques archivos Python, ordena y agrupa sus imports
con Ruff. Desde la raíz del repositorio, ejecuta `ruff check --select I --fix`
indicando las rutas de los archivos Python que hayas tocado. Antes de terminar,
verifica esas mismas rutas con `ruff check --select I`.
