# Buzón SUNAT — fase 1: preparación de acceso

La conexión SIRE sigue siendo independiente del Buzón. Su token OAuth no
autoriza por sí mismo el visor SOL. Esta fase no contacta el Buzón ni modifica
notificaciones, archivos, credenciales de MySQL o el instalador.

## Preparación temporal

- Solo se crea después de que la API confirma explícitamente la conexión SIRE
  en producción y para el RUC seleccionado.
- Usa el RUC, usuario SOL y clave SOL recién ingresados (o cargados con la
  opción existente). No retiene el Client Secret, token de SIRE ni cookies.
- Únicamente en memoria del proceso de escritorio, con vigencia máxima de
  15 minutos o la vigencia SIRE informada si es menor. La entrega es de uso
  único y queda vinculada al identificador y RUC de la misma empresa.
- Vencimiento, cambio de empresa, nueva conexión, cierre y salida invalidan
  la preparación. Los campos de conexión se limpian como antes.
- En Python, eliminar referencias no garantiza sobrescribir físicamente RAM;
  se limita la vida de los datos y se evita persistirlos, serializarlos o
  mostrarlos. El consumidor futuro debe descartar su propia copia al terminar
  la autenticación o si falla.
- Para no ampliar innecesariamente la retención de secretos mientras todavía
  no existe un consumidor de Buzón, la preparación se activa exclusivamente
  con SYSCONTABLE_BUZON_LAB=1 en desarrollo. No hay menú ni botón nuevo aún.

## Validaciones

En PowerShell, desde la raíz del proyecto y con el entorno virtual activo:

```powershell
python -m unittest tests.test_buzon_preparacion tests.test_sunat_workspace_desktop -v
```

La prueba del escritorio usa una API simulada, no datos reales. Se puede
habilitar el laboratorio para comprobar que la conexión SIRE habitual sigue
funcionando sin mostrar ningún dato adicional:

```powershell
$env:SYSCONTABLE_BUZON_LAB = "1"
python desktop/main.py
Remove-Item Env:SYSCONTABLE_BUZON_LAB
```

## Barra de estado futura: progreso verificable

La clase ProgresoBuzon exige hitos ordenados. El conector de fase 2 deberá
notificar cada hito únicamente al verificar la condición, y el escritorio de
fase 3 se limitará a representar el número de hitos reales completados.
No habrá avance por tiempo transcurrido.

| Hito | Avance | Evidencia requerida |
| --- | --- | --- |
| Preparación de credenciales | 20% | Entrega válida para la empresa activa |
| Autenticación SOL | 40% | Sesión oficial confirmada |
| Identidad y visor | 60% | Visor accesible y correspondencia con empresa activa verificada |
| Notificaciones | 80% | Respuestas válidas y recuperación de todas las páginas del alcance solicitado |
| Mensajes | 100% | Respuestas válidas y recuperación de todas las páginas del alcance solicitado |

El porcentaje expresa hitos completados, no tiempo restante. Una intervención
manual requerida mantiene el último hito confirmado; un error conserva
el avance alcanzado y no permite emitir otros hitos. Un listado vacío solo es
éxito si SUNAT confirma que está vacío; un listado parcial o error de red no
cuenta como recuperación completa. No abrir detalles ni adjuntos
automáticamente. El acceso sin código será una opción únicamente cuando el
portal oficial la permita; si exige validación adicional, se requerirá la
intervención del usuario.

No se ha confirmado todavía una integración oficial de Buzón sin navegador.
Las fases posteriores no deben presentar SIRE autenticado como Buzón conectado.
