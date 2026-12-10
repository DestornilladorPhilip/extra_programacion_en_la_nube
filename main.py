import os
import base64
from io import StringIO
from datetime import datetime
from typing import Optional
import requests
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="API Control de Gastos Personales")

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_OWNER = os.getenv("GITHUB_OWNER")
GITHUB_REPO = os.getenv("GITHUB_REPO")
GITHUB_PATH = os.getenv("GITHUB_PATH", "gastos.csv")

###################1
def get_csv():
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{GITHUB_PATH}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    response = requests.get(url,headers=headers)
    if response.status_code != 200:
        raise HTTPException(status_code=500, detail="Error al leer gastos.csv en GitHub")
    data = response.json()
    contenido_decodificado = base64.b64decode(data["content"]).decode("utf-8")
    df = pd.read_csv(StringIO(contenido_decodificado))
    return df, data["sha"]
def save_csv(df: pd.DataFrame,sha:str,mensaje_commit:str):
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{GITHUB_PATH}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    csv_texto = df.to_csv(index=False)
    contenido_base64 = base64.b64encode(csv_texto.encode("utf-8")).decode("utf-8")
    payload = {
        "message": mensaje_commit,
        "content": contenido_base64,
        "sha": sha
    }
    response = requests.put(url, headers=headers, json=payload)
    if response.status_code not in (200, 201):
        raise HTTPException(status_code=500, detail="Error al guardar los cambios en GitHub")
########################2
def validar_formato_fecha(fecha_str:str)->str:
    try:
        datetime.strptime(fecha_str,"%Y-%m-%d")
    except ValueError:
        raise ValueError("La fecha debe tener el formato válido AAAA-MM-DD (ej. 2026-11-15)")
    return fecha_str
class GastoCreate(BaseModel):
    descripcion: str = Field(min_length=1)
    categoria: str = Field(min_length=1)
    monto: float = Field(gt=0)
    fecha: str
    metodo_pago: str = Field(min_length=1)
    @field_validator("descripcion", "categoria", "metodo_pago")
    @classmethod
    def no_vacio(cls,v:str) -> str:
        if not v.strip():
            raise ValueError("El campo no puede estar vacío o contener solo espacios")
        return v.strip()
    @field_validator("fecha")
    @classmethod
    def check_fecha(cls, v: str) -> str:
        return validar_formato_fecha(v)
class GastoUpdate(BaseModel):
    descripcion: Optional[str]=Field(default=None, min_length=1)
    categoria: Optional[str]=Field(default=None, min_length=1)
    monto: Optional[float]=Field(default=None, gt=0)
    fecha: Optional[str]=None
    metodo_pago: Optional[str]=Field(default=None, min_length=1)
    @field_validator("descripcion","categoria","metodo_pago")
    @classmethod
    def no_vacio_opcional(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("El campo no puede estar vacío")
        return v.strip() if v is not None else None
    @field_validator("fecha")
    @classmethod
    def check_fecha_opcional(cls,v:Optional[str])->Optional[str]:
        if v is not None:
            return validar_formato_fecha(v)
        return v
##########################3
@app.get("/")
def raiz():
    return {"mensaje": "Bienvenido a mi API"}
@app.get("/resumen")
def obtener_resumen():
    df, _ = get_csv()
    if df.empty:
        return {
            "total_gastado": 0.0,
            "numero_gastos": 0,
            "monto_promedio": 0.0,
            "categoria_mayor_gasto": None
        }
    total = float(df["monto"].sum())
    cantidad=int(len(df))
    promedio=float(df["monto"].mean())
    categoria_top=str(df.groupby("categoria")["monto"].sum().idxmax())
    return {
        "total_gastado": round(total,2),
        "numero_gastos": cantidad,
        "monto_promedio": round(promedio,2),
        "categoria_mayor_gasto": categoria_top
    }
@app.get("/gastos/por-categoria/{categoria}")
def gastos_por_categoria(categoria:str):
    df, _ = get_csv()
    filtrados = df[df["categoria"].str.lower()==categoria.strip().lower()]
    if filtrados.empty:
        raise HTTPException(status_code=404, detail="No se encontraron gastos para esa categoría")
    return filtrados.to_dict(orient="records")
@app.get("/gastos/por-fecha")
def gastos_por_fecha(fecha_inicio:str,fecha_final:str):
    try:
        validar_formato_fecha(fecha_inicio)
        validar_formato_fecha(fecha_final)
    except ValueError as e:
        raise HTTPException(status_code=400,detail=str(e))
    if fecha_inicio > fecha_final:
        raise HTTPException(status_code=400,detail="La fecha inicial no puede ser posterior a la fecha final")
    df, _ = get_csv()
    filtrados = df[(df["fecha"]>=fecha_inicio) & (df["fecha"]<=fecha_final)]
    return filtrados.to_dict(orient="records")
##############4
@app.get("/gastos")
def mostrar_gastos():
    df, _ = get_csv()
    return df.to_dict(orient="records")
@app.get("/gastos/{id}")
def obtener_gasto_por_id(id:int):
    df, _ = get_csv()
    fila = df[df["id"]==id]
    if fila.empty:
        raise HTTPException(status_code=404,detail="Gasto no encontrado")
    return fila.to_dict(orient="records")[0]
@app.post("/gastos", status_code=201)
def crear_gasto(gasto: GastoCreate):
    df, sha=get_csv()
    nuevo_id=int(df["id"].max()) + 1 if not df.empty else 1
    nuevo_registro = {"id":nuevo_id,**gasto.model_dump()}
    df_actualizado = pd.concat([df,pd.DataFrame([nuevo_registro])],ignore_index=True)
    save_csv(df_actualizado, sha, f"POST: Agregar gasto id {nuevo_id}")
    return {"mensaje":"Gasto registrado en GitHub", "gasto": nuevo_registro}
@app.put("/gastos/{id}")
def reemplazar_gasto(id:int,gasto:GastoCreate):
    df, sha = get_csv()
    indices = df.index[df["id"]==id].tolist()
    if not indices:
        raise HTTPException(status_code=404,detail="Gasto no encontrado")
    idx = indices[0]
    datos_nuevos = {"id": id, **gasto.model_dump()}
    for col, val in datos_nuevos.items():
        df.at[idx, col]=val
    save_csv(df, sha, f"PUT: Reemplazar gasto id {id}")
    return {"mensaje":"Gasto reemplazado en GitHub","gasto":datos_nuevos}
@app.patch("/gastos/{id}")
def actualizar_gasto_parcial(id:int,gasto:GastoUpdate):
    df, sha = get_csv()
    indices = df.index[df["id"]==id].tolist()
    if not indices:
        raise HTTPException(status_code=404, detail="Gasto no encontrado")
    cambios = gasto.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status_code=400, detail="No se enviaron campos válidos para actualizar")
    idx = indices[0]
    for col, val in cambios.items():
        df.at[idx, col]=val
    gasto_actualizado = df.loc[idx].to_dict()
    save_csv(df, sha, f"PATCH: Actualizar gasto id {id}")
    return {"mensaje": "Gasto actualizado parcialmente en GitHub", "gasto":gasto_actualizado}
@app.delete("/gastos/{id}")
def eliminar_gasto(id: int):
    df, sha = get_csv()
    if df[df["id"]==id].empty:
        raise HTTPException(status_code=404,detail="Gasto no encontrado")
    df_actualizado = df[df["id"] != id].reset_index(drop=True)
    save_csv(df_actualizado, sha, f"DELETE: Eliminar gasto id {id}")
    return {"mensaje": f"Gasto con id {id} eliminado correctamente de GitHub"}