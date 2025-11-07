from flask import Flask, request, jsonify
import requests
import os
import logging
from datetime import datetime, timedelta
import json

app = Flask(__name__)

# Configuración
BOT_TOKEN = os.environ.get('BOT_TOKEN')
APPSHEET_WEBHOOK_URL = os.environ.get('APPSHEET_WEBHOOK_URL')
WEBHOOK_URL = os.environ.get('WEBHOOK_URL')  # Tu URL de Render

# Configurar logging
logging.basicConfig(level=logging.INFO)

# Base de datos en memoria (para pruebas)
user_sessions = {}

def send_telegram_message(chat_id, text, reply_markup=None):
    """Envía mensaje a Telegram"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'Markdown'
    }
    if reply_markup:
        payload['reply_markup'] = reply_markup
    
    try:
        response = requests.post(url, json=payload)
        return response.status_code == 200
    except Exception as e:
        logging.error(f"Error enviando mensaje: {e}")
        return False

def send_appsheet_data(record_data):
    """Envía datos a AppSheet"""
    if not APPSHEET_WEBHOOK_URL:
        logging.error("URL de AppSheet no configurada")
        return False
    
    try:
        record = {
            "action": "add",
            "record": record_data
        }
        
        response = requests.post(
            APPSHEET_WEBHOOK_URL, 
            json=record,
            headers={'Content-Type': 'application/json'}
        )
        
        logging.info(f"Respuesta AppSheet: {response.status_code}")
        return response.status_code == 200
    except Exception as e:
        logging.error(f"Error enviando a AppSheet: {e}")
        return False

def cleanup_old_sessions():
    """Limpia sesiones antiguas"""
    current_time = datetime.now()
    expired_sessions = []
    
    for chat_id, session in user_sessions.items():
        if current_time - session['last_activity'] > timedelta(minutes=10):
            expired_sessions.append(chat_id)
    
    for chat_id in expired_sessions:
        del user_sessions[chat_id]
        logging.info(f"Sesión expirada: {chat_id}")

def handle_message(chat_id, text, message_data):
    """Maneja los mensajes de texto"""
    cleanup_old_sessions()
    
    # Inicializar sesión si no existe
    if chat_id not in user_sessions:
        user_sessions[chat_id] = {
            'step': 'start',
            'data': {},
            'last_activity': datetime.now()
        }
    
    session = user_sessions[chat_id]
    session['last_activity'] = datetime.now()
    
    # Comandos especiales
    if text == '/start':
        session['step'] = 'waiting_biomasa'
        session['data'] = {}
        send_telegram_message(
            chat_id,
            "🌿 *Bienvenido al Registro de Pasturas* \n\n"
            "Vamos a registrar los datos paso a paso. \n\n"
            "Primero, ingresa la *Biomasa* en kg/ha:"
        )
        return
    
    if text == '/cancelar':
        del user_sessions[chat_id]
        send_telegram_message(chat_id, "❌ Registro cancelado. Envía /start para comenzar.")
        return
    
    if text == '/estado':
        estado = f"📊 *Estado actual:*\nPaso: {session['step']}\nDatos: {json.dumps(session['data'], indent=2)}"
        send_telegram_message(chat_id, estado)
        return
    
    # Lógica de pasos
    if session['step'] == 'waiting_biomasa':
        if text.replace('.', '').isdigit() and float(text) > 0:
            session['data']['biomasa'] = text
            session['step'] = 'waiting_altura'
            send_telegram_message(
                chat_id, 
                f"✅ Biomasa registrada: {text} kg/ha\n\n"
                "Ahora ingresa la *Altura* del pasto en cm:"
            )
        else:
            send_telegram_message(
                chat_id,
                "❌ Por favor, ingresa un número válido para la biomasa (ej: 1500):"
            )
    
    elif session['step'] == 'waiting_altura':
        if text.replace('.', '').isdigit() and float(text) > 0:
            session['data']['altura'] = text
            session['step'] = 'waiting_photo'
            send_telegram_message(
                chat_id,
                f"✅ Altura registrada: {text} cm\n\n"
                "Ahora envía una *foto* del pasto:"
            )
        else:
            send_telegram_message(
                chat_id,
                "❌ Por favor, ingresa un número válido para la altura (ej: 30):"
            )
    
    elif session['step'] == 'waiting_confirmation':
        if text.lower() in ['si', 'sí', 'yes']:
            # Enviar datos a AppSheet
            record_data = {
                'Usuario': str(chat_id),
                'Biomasa': session['data']['biomasa'],
                'Altura': session['data']['altura'],
                'Ubicacion': f"{session['data']['lat']}, {session['data']['lon']}",
                'FotoURL': session['data'].get('photo_url', ''),
                'Fecha': datetime.now().isoformat(),
                'Estado': 'completado_via_telegram'
            }
            
            if send_appsheet_data(record_data):
                send_telegram_message(
                    chat_id,
                    "✅ *Registro completado exitosamente!* \n\n"
                    "Los datos han sido guardados en el sistema. "
                    "Puedes empezar un nuevo registro enviando /start"
                )
            else:
                send_telegram_message(
                    chat_id,
                    "❌ *Error al guardar los datos.* \n\n"
                    "Por favor, intenta nuevamente enviando /start"
                )
            
            del user_sessions[chat_id]
            
        elif text.lower() in ['no', 'cancelar']:
            session['step'] = 'waiting_biomasa'
            session['data'] = {}
            send_telegram_message(
                chat_id,
                "🔄 Empezando nuevo registro... \n\n"
                "Ingresa la *Biomasa* en kg/ha:"
            )
        else:
            send_telegram_message(
                chat_id,
                "Por favor, responde con *SI* o *NO*:"
            )

def handle_photo(chat_id, photo_data):
    """Maneja envío de fotos"""
    if chat_id not in user_sessions:
        send_telegram_message(chat_id, "❌ Primero envía /start para comenzar.")
        return
    
    session = user_sessions[chat_id]
    
    if session['step'] == 'waiting_photo':
        # Obtener el file_id de la foto (la de mejor calidad es la última)
        file_id = photo_data[-1]['file_id']
        session['data']['photo_file_id'] = file_id
        session['step'] = 'waiting_location'
        
        send_telegram_message(
            chat_id,
            "📸 ¡Foto recibida! \n\n"
            "Ahora envía tu *ubicación GPS* usando el clip 📎 en Telegram:"
        )
    else:
        send_telegram_message(
            chat_id,
            f"ℹ️ Actualmente estoy esperando: {session['step'].replace('waiting_', '')}"
        )

def handle_location(chat_id, location_data):
    """Maneja envío de ubicación"""
    if chat_id not in user_sessions:
        send_telegram_message(chat_id, "❌ Primero envía /start para comenzar.")
        return
    
    session = user_sessions[chat_id]
    
    if session['step'] == 'waiting_location':
        session['data']['lat'] = location_data['latitude']
        session['data']['lon'] = location_data['longitude']
        session['step'] = 'waiting_confirmation'
        
        # Mostrar resumen
        resumen = (
            f"📋 *Resumen de tu registro:*\n\n"
            f"🌿 Biomasa: {session['data']['biomasa']} kg/ha\n"
            f"📏 Altura: {session['data']['altura']} cm\n"
            f"📍 Ubicación: {session['data']['lat']:.4f}, {session['data']['lon']:.4f}\n"
            f"📸 Foto: ✅ Recibida\n\n"
            f"¿Todo correcto? Responde *SI* para confirmar o *NO* para empezar de nuevo."
        )
        
        send_telegram_message(chat_id, resumen)
    else:
        send_telegram_message(
            chat_id,
            f"ℹ️ Actualmente estoy esperando: {session['step'].replace('waiting_', '')}"
        )

@app.route('/webhook', methods=['POST'])
def webhook():
    """Endpoint principal para webhook de Telegram"""
    try:
        data = request.get_json()
        
        if 'message' in data:
            message = data['message']
            chat_id = message['chat']['id']
            text = message.get('text', '')
            photo = message.get('photo')
            location = message.get('location')
            
            if text:
                handle_message(chat_id, text, message)
            elif photo:
                handle_photo(chat_id, photo)
            elif location:
                handle_location(chat_id, location)
        
        return jsonify({'status': 'ok'})
    
    except Exception as e:
        logging.error(f"Error en webhook: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/set_webhook', methods=['GET'])
def set_webhook():
    """Configura el webhook en Telegram"""
    if not WEBHOOK_URL:
        return "WEBHOOK_URL no configurada", 400
    
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook?url={WEBHOOK_URL}/webhook"
    response = requests.get(url)
    
    return jsonify({
        'status': response.status_code,
        'message': response.text
    })

@app.route('/health', methods=['GET'])
def health_check():
    """Endpoint para verificar que el servidor está funcionando"""
    return jsonify({'status': 'healthy', 'timestamp': datetime.now().isoformat()})

@app.route('/')
def home():
    return "🤖 Bot de Telegram para Registro de Pasturas - Funcionando correctamente"

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
