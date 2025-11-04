#!/usr/bin/env python3
"""
Script para sincronizar el contenido completo de tareas locales a páginas de Notion.

Este script:
1. Lee todos los archivos .md del directorio .claude/docs/tasks/
2. Extrae el ID de cada tarea (TAREA-XXX)
3. Busca la página correspondiente en Notion por ese ID
4. Convierte el contenido markdown a bloques de Notion
5. Agrega el contenido completo a la página de Notion

Uso:
    python .claude/scripts/sync-tasks-to-notion.py <database_id>

Ejemplo:
    python .claude/scripts/sync-tasks-to-notion.py 29afa700b0b380fb9154f33ad3c902dc
"""

import os
import sys
import re
from pathlib import Path
from typing import List, Dict, Optional
import requests
import json

# Intentar cargar variables de entorno desde .env
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv no está instalado, usar variables de entorno del sistema
    pass

# Configuración
NOTION_API_VERSION = "2022-06-28"
TASKS_DIR = ".claude/docs/tasks"


def get_notion_token() -> str:
    """Obtiene el token de Notion de las variables de entorno."""
    token = os.getenv("NOTION_API_KEY") or os.getenv("NOTION_TOKEN")
    if not token:
        raise ValueError(
            "NOTION_API_KEY o NOTION_TOKEN no encontrado en variables de entorno.\n\n"
            "Opciones para configurarlo:\n"
            "1. Crear archivo .env en la raíz del proyecto:\n"
            "   NOTION_API_KEY=secret_tu_token_aqui\n\n"
            "2. Exportar en la terminal:\n"
            "   export NOTION_API_KEY='tu_token_aqui'\n\n"
            "3. Pasar inline:\n"
            "   NOTION_API_KEY='tu_token' python3 script.py <database_id>\n\n"
            "Obtén tu token en: https://www.notion.so/my-integrations"
        )
    return token


def get_notion_headers(token: str) -> Dict[str, str]:
    """Retorna los headers necesarios para la API de Notion."""
    return {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_API_VERSION,
        "Content-Type": "application/json",
    }


def read_task_file(file_path: Path) -> Optional[Dict[str, str]]:
    """Lee un archivo de tarea y extrae su ID y contenido completo."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Extraer ID de la tarea (formato: **ID:** TAREA-XXX)
        id_match = re.search(r'\*\*ID:\*\*\s+(TAREA-\d+)', content)
        if not id_match:
            print(f"⚠️  No se encontró ID en {file_path.name}")
            return None

        task_id = id_match.group(1)
        return {
            "id": task_id,
            "filename": file_path.name,
            "content": content
        }
    except Exception as e:
        print(f"❌ Error leyendo {file_path}: {e}")
        return None


def get_all_tasks(tasks_dir: str = TASKS_DIR) -> List[Dict[str, str]]:
    """Lee todos los archivos de tareas del directorio."""
    tasks_path = Path(tasks_dir)
    if not tasks_path.exists():
        raise FileNotFoundError(f"Directorio {tasks_dir} no encontrado")

    tasks = []
    for file_path in sorted(tasks_path.glob("TAREA-*.md")):
        task = read_task_file(file_path)
        if task:
            tasks.append(task)

    return tasks


def query_database(database_id: str, headers: Dict[str, str]) -> List[Dict]:
    """Obtiene todas las páginas de la base de datos de Notion."""
    url = f"https://api.notion.com/v1/databases/{database_id}/query"

    all_results = []
    has_more = True
    start_cursor = None

    while has_more:
        payload = {"page_size": 100}
        if start_cursor:
            payload["start_cursor"] = start_cursor

        response = requests.post(url, headers=headers, json=payload)

        if response.status_code != 200:
            raise Exception(f"Error querying database: {response.status_code} - {response.text}")

        data = response.json()
        all_results.extend(data.get("results", []))
        has_more = data.get("has_more", False)
        start_cursor = data.get("next_cursor")

    return all_results


def extract_task_id_from_page(page: Dict) -> Optional[str]:
    """Extrae el ID de la tarea desde las propiedades de la página de Notion."""
    try:
        # Buscar en el campo "Descripción" que contiene "TAREA-XXX:"
        descripcion = page.get("properties", {}).get("Descripción", {})
        rich_text = descripcion.get("rich_text", [])

        if rich_text and len(rich_text) > 0:
            text = rich_text[0].get("plain_text", "")
            match = re.search(r'(TAREA-\d+)', text)
            if match:
                return match.group(1)

        return None
    except Exception as e:
        print(f"⚠️  Error extrayendo ID de página: {e}")
        return None


def markdown_to_notion_blocks(markdown_content: str) -> List[Dict]:
    """
    Convierte contenido markdown a bloques de Notion.

    Soporta:
    - Títulos (# y ##)
    - Párrafos
    - Listas con viñetas (-)
    - Listas numeradas
    - Bloques de código (```)
    - Líneas horizontales (---)
    """
    blocks = []
    lines = markdown_content.split('\n')

    i = 0
    while i < len(lines):
        line = lines[i]

        # Saltar líneas vacías (pero agregar un párrafo vacío para espaciado)
        if not line.strip():
            i += 1
            continue

        # Títulos con #
        if line.startswith('# ') and not line.startswith('##'):
            # Título principal (heading_1) - saltar, ya está en el título de la página
            i += 1
            continue

        # Subtítulos con ##
        elif line.startswith('## '):
            blocks.append({
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{
                        "type": "text",
                        "text": {"content": line.replace('## ', '').strip()},
                        "annotations": {"bold": True}
                    }]
                }
            })
            i += 1
            continue

        # Listas con viñetas
        elif line.strip().startswith('- [ ]') or line.strip().startswith('- [x]'):
            # Checkbox items
            checked = '[x]' in line
            text = re.sub(r'^-\s*\[[ x]\]\s*', '', line.strip())
            blocks.append({
                "type": "bulleted_list_item",
                "bulleted_list_item": {
                    "rich_text": [{
                        "type": "text",
                        "text": {"content": text}
                    }]
                }
            })
            i += 1
            continue

        elif line.strip().startswith('- '):
            # Lista normal con viñetas
            text = line.strip()[2:]
            blocks.append({
                "type": "bulleted_list_item",
                "bulleted_list_item": {
                    "rich_text": [{
                        "type": "text",
                        "text": {"content": text}
                    }]
                }
            })
            i += 1
            continue

        # Bloques de código
        elif line.strip().startswith('```'):
            code_lines = []
            language = line.strip()[3:].strip() or "plain text"
            i += 1

            while i < len(lines) and not lines[i].strip().startswith('```'):
                code_lines.append(lines[i])
                i += 1

            # Notion API limita bloques de código a 2000 caracteres
            code_text = '\n'.join(code_lines)
            if len(code_text) > 1900:
                # Dividir en párrafos si es muy largo
                blocks.append({
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{
                            "type": "text",
                            "text": {"content": f"[Código {language}]"}
                        }]
                    }
                })
                blocks.append({
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{
                            "type": "text",
                            "text": {"content": code_text[:1900] + "..."}
                        }]
                    }
                })
            else:
                blocks.append({
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{
                            "type": "text",
                            "text": {"content": code_text},
                            "annotations": {"code": True}
                        }]
                    }
                })

            i += 1
            continue

        # Líneas horizontales (---)
        elif line.strip() == '---':
            # Agregar un párrafo vacío para separación visual
            blocks.append({
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{
                        "type": "text",
                        "text": {"content": "━━━━━━━━━━━━━━━━━━━━"}
                    }]
                }
            })
            i += 1
            continue

        # Texto en negrita (**texto**)
        elif '**' in line:
            # Párrafo con formato
            parts = []
            segments = re.split(r'(\*\*.*?\*\*)', line)

            for segment in segments:
                if segment.startswith('**') and segment.endswith('**'):
                    # Texto en negrita
                    text = segment[2:-2]
                    parts.append({
                        "type": "text",
                        "text": {"content": text},
                        "annotations": {"bold": True}
                    })
                elif segment:
                    # Texto normal
                    parts.append({
                        "type": "text",
                        "text": {"content": segment}
                    })

            if parts:
                blocks.append({
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": parts
                    }
                })
            i += 1
            continue

        # Párrafo normal
        else:
            # Limitar longitud de texto (Notion tiene límite de ~2000 caracteres por bloque)
            text = line.strip()
            if len(text) > 1900:
                text = text[:1900] + "..."

            blocks.append({
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{
                        "type": "text",
                        "text": {"content": text}
                    }]
                }
            })
            i += 1

    return blocks


def append_blocks_to_page(page_id: str, blocks: List[Dict], headers: Dict[str, str]) -> bool:
    """Agrega bloques de contenido a una página de Notion."""
    url = f"https://api.notion.com/v1/blocks/{page_id}/children"

    # Notion limita a 100 bloques por request
    batch_size = 100

    for i in range(0, len(blocks), batch_size):
        batch = blocks[i:i + batch_size]
        payload = {"children": batch}

        response = requests.patch(url, headers=headers, json=payload)

        if response.status_code not in [200, 201]:
            print(f"❌ Error agregando bloques: {response.status_code}")
            print(f"   Respuesta: {response.text}")
            return False

    return True


def sync_task_to_notion(task: Dict, page_id: str, headers: Dict[str, str]) -> bool:
    """Sincroniza el contenido completo de una tarea a su página de Notion."""
    print(f"📝 Sincronizando {task['id']}...")

    # Convertir markdown a bloques de Notion
    blocks = markdown_to_notion_blocks(task['content'])

    if not blocks:
        print(f"⚠️  No se generaron bloques para {task['id']}")
        return False

    print(f"   📦 {len(blocks)} bloques generados")

    # Agregar bloques a la página
    success = append_blocks_to_page(page_id, blocks, headers)

    if success:
        print(f"   ✅ Contenido agregado exitosamente")
    else:
        print(f"   ❌ Error agregando contenido")

    return success


def main():
    """Función principal del script."""
    if len(sys.argv) != 2:
        print("Uso: python sync-tasks-to-notion.py <database_id>")
        print("\nEjemplo:")
        print("  python sync-tasks-to-notion.py 29afa700b0b380fb9154f33ad3c902dc")
        sys.exit(1)

    database_id = sys.argv[1].replace('-', '')

    print("🚀 Iniciando sincronización de tareas a Notion\n")

    # Obtener token
    try:
        token = get_notion_token()
        headers = get_notion_headers(token)
    except ValueError as e:
        print(f"❌ {e}")
        sys.exit(1)

    # Leer tareas locales
    print(f"📂 Leyendo tareas de {TASKS_DIR}...")
    try:
        local_tasks = get_all_tasks()
        print(f"   ✅ {len(local_tasks)} tareas encontradas\n")
    except Exception as e:
        print(f"❌ Error leyendo tareas: {e}")
        sys.exit(1)

    # Obtener páginas de Notion
    print(f"🔍 Obteniendo páginas de Notion (database: {database_id})...")
    try:
        notion_pages = query_database(database_id, headers)
        print(f"   ✅ {len(notion_pages)} páginas encontradas\n")
    except Exception as e:
        print(f"❌ Error consultando Notion: {e}")
        sys.exit(1)

    # Crear mapeo de ID de tarea a page_id de Notion
    task_to_page = {}
    for page in notion_pages:
        task_id = extract_task_id_from_page(page)
        if task_id:
            task_to_page[task_id] = page['id']

    print(f"🗺️  {len(task_to_page)} tareas mapeadas a páginas de Notion\n")

    # Sincronizar cada tarea
    print("=" * 60)
    success_count = 0
    error_count = 0
    skipped_count = 0

    for task in local_tasks:
        task_id = task['id']

        if task_id not in task_to_page:
            print(f"⚠️  {task_id} no encontrada en Notion - saltando")
            skipped_count += 1
            continue

        page_id = task_to_page[task_id]

        if sync_task_to_notion(task, page_id, headers):
            success_count += 1
        else:
            error_count += 1

        print()

    # Resumen final
    print("=" * 60)
    print("\n📊 Resumen de sincronización:")
    print(f"   ✅ Exitosas: {success_count}/{len(local_tasks)}")
    if error_count > 0:
        print(f"   ❌ Errores: {error_count}")
    if skipped_count > 0:
        print(f"   ⚠️  Saltadas: {skipped_count}")

    print(f"\n🎉 Sincronización completada!")
    print(f"   Ver tareas en: https://notion.so/{database_id}\n")


if __name__ == "__main__":
    main()
