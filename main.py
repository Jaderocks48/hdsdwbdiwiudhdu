import os
import csv
import json
import time
import random
from urllib.parse import quote, unquote
import telebot
from telebot import types
import uuid
import sys
import threading

# --- Константы, пути и настройки ---
BASE_DATA_PATH = "/data"

DATA_DIR = os.path.join(BASE_DATA_PATH, 'collections')
SHOP_CSV = os.path.join(BASE_DATA_PATH, 'shop.csv')
CARDS_CSV = os.path.join(BASE_DATA_PATH, 'undertale_cards.csv')

INVENTORY_DIR = DATA_DIR
CARDS_FILE = CARDS_CSV

os.makedirs(BASE_DATA_PATH, exist_ok=True)

AUTO_ATTEMPT_LIMIT = 1
MAX_POSSIBLE_ATTEMPTS = 100
COOLDOWN_SECONDS = 3600

RECYCLE_RULES = {
    'Common': {'count': 5, 'type': 'attempts', 'reward': 1},
    'Uncommon': {'count': 5, 'type': 'attempts', 'reward': 3},
    'Rare': {'count': 5, 'type': 'upgrade', 'reward': 'Epic'},
    'Epic': {'count': 5, 'type': 'upgrade', 'reward': 'Legendary'},
}

RARITY_EMOJIS = {
    'Common': '⚪️',
    'Uncommon': '🟢',
    'Rare': '🔵',
    'Epic': '🟣',
    'Legendary': '🟡',
}

BOT_TOKEN = "8371273868:AAEkkN7qMA4L-DbJWoU5fhccE9SRZt6l_Zs"

bot = telebot.TeleBot(BOT_TOKEN)
pending_trades = {}

BASE_PATH = '/data'
if not os.path.exists(BASE_PATH):
    BASE_PATH = os.path.join(os.getcwd(), 'data')

ALL_CARDS = []
ALL_CARDS_BY_ID = {}
deletion_queue = []
queue_lock = threading.Lock()

def log(message):
    print(message)
    sys.stdout.flush()

def auto_delete_worker():
    while True:
        time.sleep(10)
        now = time.time()
        expired_messages = []

        with queue_lock:
            expired_messages = [msg for msg in deletion_queue if now >= msg['delete_at']]
            deletion_queue[:] = [msg for msg in deletion_queue if now < msg['delete_at']]

        for msg in expired_messages:
            try:
                print(f"🧹 [АНТИСПАМ] Пытаюсь удалить сообщение ID {msg['message_id']} в чате {msg['chat_id']}...")
                bot.delete_message(msg['chat_id'], msg['message_id'])
                print(f"✅ [АНТИСПАМ] Сообщение ID {msg['message_id']} успешно удалено!")
            except Exception as e:
                print(f"❌ [АНТИСПАМ] Не удалось удалить сообщение ID {msg['message_id']}. Ошибка: {e}")

def schedule_deletion(sent_message, delay=1800):
    if not sent_message:
        return
    chat_id = str(sent_message.chat.id)
    if sent_message.chat.type in ['group', 'supergroup']:
        try:
            group_data = load_group_attempts(chat_id)
            antispam_enabled = group_data.get('antispam_enabled', True)
            if not antispam_enabled:
                return
        except Exception:
            pass
    with queue_lock:
        deletion_queue.append({
            'chat_id': sent_message.chat.id,
            'message_id': sent_message.message_id,
            'delete_at': time.time() + delay
        })

def safe_mkdir(path):
    if not path:
        return
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass

def ensure_system():
    log(f"🔎 Проверка пути: {os.path.abspath(BASE_PATH)}")
    try:
        os.makedirs(INVENTORY_DIR, exist_ok=True)
        log(f"✅ Система инициализирована (инвентарь): {os.path.abspath(INVENTORY_DIR)}")
        if not os.path.exists(CARDS_FILE):
            log(f"📄 Файл {CARDS_FILE} не найден. Создаю шаблон...")
            with open(CARDS_FILE, 'w', encoding='utf-8') as f:
                f.write("id,name,rarity,xp,collection,location,in_pool,drop_chance,image\n")
                f.write("1,Frisk,Epic,100,Undertale,RUINS,1,10,https://i.imgur.com/Zf6m6Xv.png\n")
        return True
    except Exception as e:
        log(f"❌ Ошибка инициализации: {e}")
        return False

def load_cards_to_memory():
    global ALL_CARDS, ALL_CARDS_BY_ID
    try:
        with open(CARDS_FILE, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            ALL_CARDS = [row for row in reader if row.get('in_pool') == '1']
            ALL_CARDS_BY_ID = {str(row['id']): row for row in ALL_CARDS if 'id' in row}
        if ALL_CARDS:
            log("--- [СПИСОК ЗАГРУЖЕННЫХ КАРТ] ---")
            for card in ALL_CARDS:
                log(f"ID: {card.get('id')} | Название: {card.get('name')} | Редкость: {card.get('rarity')}")
            log(f"✅ Успешно загружено: {len(ALL_CARDS)} шт.")
            log("---------------------------------")
        else:
            log("⚠️ ВНИМАНИЕ: В файле CSV нет карт с in_pool=1")
        return True
    except Exception as e:
        log(f"❌ Ошибка при чтении карт: {e}")
        return False

def load_cards():
    global ALL_CARDS
    if not ALL_CARDS:
        load_cards_to_memory()
    return ALL_CARDS

def get_card_by_id(card_id):
    global ALL_CARDS_BY_ID
    if not ALL_CARDS_BY_ID:
        load_cards_to_memory()
    return ALL_CARDS_BY_ID.get(str(card_id), None)

def ensure_cards_csv():
    if not os.path.exists(CARDS_CSV):
        log(f"📄 Файл {CARDS_CSV} не найден. Создаю базу карт...")
        safe_mkdir(os.path.dirname(CARDS_CSV))
        with open(CARDS_CSV, 'w', encoding='utf-8', newline='') as csvfile:
            fieldnames = ['id', 'name', 'rarity', 'xp', 'collection', 'location', 'in_pool', 'drop_chance', 'image']
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerow({
                'id': '1',
                'name': 'Frisk',
                'rarity': 'Epic',
                'xp': '100',
                'collection': 'Undertale',
                'location': 'RUINS',
                'in_pool': '1',
                'drop_chance': '10',
                'image': 'https://i.ibb.co/5jMGqMH/test-frisk.png'
            })

def ensure_group_dirs(chat_id):
    safe_mkdir(BASE_DATA_PATH)
    safe_mkdir(os.path.join(DATA_DIR, str(chat_id)))

def get_group_dir(chat_id):
    return os.path.join(DATA_DIR, str(chat_id))

def get_user_csv_path(chat_id, user_id):
    return os.path.join(get_group_dir(chat_id), f"{user_id}_cards.csv")

def get_user_info_path(chat_id, user_id):
    return os.path.join(get_group_dir(chat_id), f"{user_id}_info.json")

def get_group_state_path(chat_id):
    return os.path.join(get_group_dir(chat_id), "group_attempts.json")

def ensure_group_attempts(chat_id):
    ensure_group_dirs(chat_id)
    path = get_group_state_path(chat_id)
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"users": {}}, f, ensure_ascii=False, indent=2)

def save_group_attempts(chat_id, data):
    ensure_group_dirs(chat_id)
    path = get_group_state_path(chat_id)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_group_attempts(chat_id):
    ensure_group_attempts(chat_id)
    path = get_group_state_path(chat_id)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                data = {}
    except Exception:
        data = {}
    if "users" not in data or not isinstance(data["users"], dict):
        data["users"] = {}
    return data

def save_user_info(chat_id, user):
    ensure_group_dirs(chat_id)
    user_info = {
        "id": user.id,
        "username": getattr(user, "username", ""),
        "first_name": getattr(user, "first_name", ""),
        "last_name": getattr(user, "last_name", "")
    }
    path = get_user_info_path(chat_id, user.id)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(user_info, f, ensure_ascii=False, indent=2)

def get_user_info(chat_id, user_id):
    path = get_user_info_path(chat_id, user_id)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_group_info(message):
    chat_id = str(message.chat.id)
    chat_title = message.chat.title if message.chat.type != 'private' else "Личные сообщения"
    ensure_group_dirs(chat_id)
    path = os.path.join(get_group_dir(chat_id), "group_info.json")
    group_info = {
        "chat_id": chat_id,
        "title": chat_title,
        "last_update": int(time.time())
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(group_info, f, ensure_ascii=False, indent=2)

def get_group_title(chat_id):
    path = os.path.join(get_group_dir(chat_id), "group_info.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("title", f"Группа {chat_id}")
        except Exception:
            pass
    return f"Группа {chat_id}"

def choose_card(cards):
    try:
        chances = [float(card.get('drop_chance', 0)) for card in cards]
    except ValueError:
        chances = [0 for _ in cards]
    total = sum(chances)
    if total <= 0:
        return random.choice(cards)
    r = random.uniform(0, total)
    cursor = 0
    for i, chance in enumerate(chances):
        cursor += chance
        if r <= cursor:
            return cards[i]
    return cards[-1]

def load_user_collection(chat_id, user_id):
    path = get_user_csv_path(chat_id, user_id)
    if not os.path.exists(path):
        return []
    cards = []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return []
            for row in reader:
                row = dict(row)
                row.pop('image', None)
                cards.append(row)
    except Exception:
        pass
    return cards

def load_user_collection_safe(chat_id, user_id):
    ensure_group_dirs(chat_id)
    path = get_user_csv_path(chat_id, user_id)
    if not os.path.exists(path):
        return []
    cards = []
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row:
                    row = dict(row)
                    row.pop('image', None)
                    cards.append(row)
    except Exception:
        pass
    return cards

def add_card_to_user_csv(chat_id, user_id, card):
    ensure_group_dirs(chat_id)
    collection = load_user_collection(chat_id, user_id)
    path = get_user_csv_path(chat_id, user_id)
    found = False
    for item in collection:
        if str(item['id']) == str(card['id']):
            item['count'] = int(item.get('count', 1)) + 1
            found = True
            break
    if not found:
        collection.append({
            'id': card['id'],
            'name': card['name'],
            'rarity': card['rarity'],
            'xp': card['xp'],
            'collection': card['collection'],
            'location': card['location'],
            'count': 1
        })
    with open(path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['id', 'name', 'rarity', 'xp', 'collection', 'location', 'count'])
        writer.writeheader()
        writer.writerows(collection)

def remove_card_from_user_csv(chat_id, user_id, card_id):
    collection = load_user_collection(chat_id, user_id)
    new_collection = []
    for item in collection:
        if str(item['id']) == str(card_id):
            count = int(item.get('count', 1))
            if count > 1:
                item['count'] = count - 1
                new_collection.append(item)
        else:
            new_collection.append(item)
    path = get_user_csv_path(chat_id, user_id)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['id', 'name', 'rarity', 'xp', 'collection', 'location', 'count'])
        writer.writeheader()
        writer.writerows(new_collection)

def get_safe_card_image(card):
    card_id = str(card.get('id'))
    db_card = get_card_by_id(card_id)
    img = db_card.get('image', '').strip() if db_card else ''
    if not img or not img.startswith('http'):
        return "https://i.imgur.com/Zf6m6Xv.png"
    return img

def can_attempt(group_data, user_id):
    user_id = str(user_id)
    now = int(time.time())
    user_stats = group_data['users'].get(user_id, {
        'attempts_left': AUTO_ATTEMPT_LIMIT,
        'last_attempt_time': 0
    })
    current_attempts = user_stats.get('attempts_left', 0)
    last_time = user_stats.get('last_attempt_time', 0)
    seconds_passed = now - last_time
    if current_attempts < AUTO_ATTEMPT_LIMIT:
        if seconds_passed >= COOLDOWN_SECONDS:
            return AUTO_ATTEMPT_LIMIT, 0
        wait = COOLDOWN_SECONDS - seconds_passed
        return 0, max(wait, 0)
    return current_attempts, 0

def update_attempt(group_data, user_id):
    user_id = str(user_id)
    now = int(time.time())
    if user_id not in group_data['users']:
        group_data['users'][user_id] = {
            'attempts_left': AUTO_ATTEMPT_LIMIT,
            'last_attempt_time': 0,
            'cards': {}
        }
    stats = group_data['users'][user_id]
    available, _ = can_attempt(group_data, user_id)
    new_count = max(0, available - 1)
    stats['attempts_left'] = new_count
    if new_count == 0:
        stats['last_attempt_time'] = now

def add_bonus_attempts(group_data, user_id, amount):
    user_id = str(user_id)
    if user_id not in group_data['users']:
        group_data['users'][user_id] = {
            'attempts_left': 0,
            'last_attempt_time': 0,
            'cards': {}
        }
    group_data['users'][user_id]['attempts_left'] += amount

def send_card_page(chat_id, owner_id, cards, index, message_id=None, user_info=None, query=None):
    owner_id = str(owner_id)
    chat_id = str(chat_id)
    if not cards:
        msg_text = "🗄 <b>Ничего не найдено.</b>"
        if message_id:
            try:
                bot.edit_message_caption(msg_text, chat_id, message_id, parse_mode='HTML')
            except Exception:
                bot.edit_message_text(msg_text, chat_id, message_id, parse_mode='HTML')
        else:
            bot.send_message(chat_id, msg_text, parse_mode='HTML')
        return

    if index < 0:
        index = len(cards) - 1
    if index >= len(cards):
        index = 0

    card = cards[index]
    total = len(cards)
    display_name = (user_info or {}).get('first_name', 'Игрок')
    q_note = f"\n🔍 Поиск: <i>{query}</i>\n" if query else "\n"

    caption = (
        f"🗂 <b>Коллекция</b> — {display_name}\n"
        f"{q_note}"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🃏 Имя: <b>{card.get('name', '???')}</b>\n"
        f"✨ Редкость: <code>{card.get('rarity', 'Обычная')}</code>\n"
        f"🌳 Локация: <code>{card.get('location', 'RUINS')}</code>\n"
        f"⭐ Опыт: <code>{card.get('xp', 0)} XP</code>\n"
        f"📦 В наличии: {card.get('count', 1)} шт.\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"[{index + 1}/{total}]"
    )

    q_enc = f"_{quote(query, safe='')}" if query else ""
    tail = f"{index}{q_enc}"
    max_tail = 64 - len(f"prev_{owner_id}_") - 1
    if len(tail) > max_tail and query:
        room = max(0, max_tail - len(f"{index}_") - 3)
        q_short = quote(query[:room], safe='') if room else ""
        tail = f"{index}_{q_short}"

    markup = types.InlineKeyboardMarkup(row_width=3)
    markup.add(
        types.InlineKeyboardButton("⬅️", callback_data=f"prev_{owner_id}_{tail}"),
        types.InlineKeyboardButton(f"{index + 1}/{total}", callback_data="coll_ignore"),
        types.InlineKeyboardButton("➡️", callback_data=f"next_{owner_id}_{tail}"),
    )
    markup.add(types.InlineKeyboardButton("🔍 Поиск", callback_data=f"search_{owner_id}"))
    markup.add(types.InlineKeyboardButton("❌ Закрыть", callback_data="coll_close"))
    photo = get_safe_card_image(card)
    try:
        if message_id:
            try:
                bot.edit_message_media(
                    media=types.InputMediaPhoto(photo, caption=caption, parse_mode='HTML'),
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=markup,
                )
            except Exception:
                pass
        else:
            bot.send_photo(chat_id, photo, caption=caption, reply_markup=markup, parse_mode='HTML')
    except Exception:
        bot.send_message(chat_id, "⚠️ Ошибка отображения карты.", parse_mode='HTML')

def process_search_step(message, owner_id):
    chat_id = str(message.chat.id)
    query = message.text.strip()
    collection = load_user_collection(chat_id, owner_id)
    filtered_cards = [card for card in collection if query.lower() in str(card.get('name', '')).lower()]
    if not filtered_cards:
        bot.reply_to(message, f"❌ «{query}» не найден.")
        return
    user_info = get_user_info(chat_id, owner_id)
    send_card_page(chat_id, owner_id, filtered_cards, 0, user_info=user_info, query=query)

def recycle_cards(chat_id, user_id, rarity_name):
    rule = RECYCLE_RULES.get(rarity_name.upper())
    if not rule:
        return False, "Для этой категории нет правил переработки."

    collection = load_user_collection(chat_id, user_id)
    duplicate_cards = []
    total_duplicates = 0
    for card in collection:
        if card['rarity'].upper() == rarity_name.upper():
            count = int(card.get('count', 1))
            if count > 1:
                extra_copies = count - 1
                duplicate_cards.append({'id': card['id'], 'extra': extra_copies})
                total_duplicates += extra_copies

    if total_duplicates < rule['count']:
        return False, f"Недостаточно повторок! Нужно {rule['count']} лишних карт {rarity_name}, а у вас есть только {total_duplicates}."

    to_remove = rule['count']
    for item in duplicate_cards:
        if to_remove <= 0:
            break
        can_take = min(item['extra'], to_remove)
        for _ in range(can_take):
            remove_card_from_user_csv(chat_id, user_id, item['id'])
            to_remove -= 1

    if rule['type'] == 'attempts':
        group_data = load_group_attempts(chat_id)
        u_id = str(user_id)
        if u_id not in group_data['users']:
            group_data['users'][u_id] = {
                'attempts_left': AUTO_ATTEMPT_LIMIT,
                'last_attempt_time': 0,
                'coins': 0,
                'shop_purchases': {}
            }
        group_data['users'][u_id]['attempts_left'] += rule['reward']
        save_group_attempts(chat_id, group_data)
        return True, f"✅ Вы обменяли {rule['count']} повторок {rarity_name} на {rule['reward']} попыток!"
    elif rule['type'] == 'upgrade':
        all_cards = load_cards()
        possible = [c for c in all_cards if c['rarity'].upper() == rule['reward'].upper()]
        if not possible:
            return False, f"Ошибка: Карты категории {rule['reward']} не найдены в базе."
        new_card = random.choice(possible)
        add_card_to_user_csv(chat_id, user_id, new_card)
        return True, f"✨ Улучшение! Вы обменяли повторки {rarity_name} на карту из <b>{rule['reward']}</b>: <b>{new_card['name']}</b>!"
    return False, "Что-то пошло не так при переработке."

def load_shop_items():
    items = []
    if not os.path.exists(SHOP_CSV):
        return items
    with open(SHOP_CSV, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            items.append(row)
    return items

def update_shop_stock(shop_item_id):
    if not os.path.exists(SHOP_CSV):
        return
    items = load_shop_items()
    if not items:
        return
    fieldnames = ['shop_item_id', 'card_id', 'stock', 'max_per_user', 'price']
    changed = False
    for row in items:
        if str(row.get('shop_item_id', '')) != str(shop_item_id):
            continue
        try:
            current = int(row.get('stock', 0))
        except (TypeError, ValueError):
            current = 0
        row['stock'] = str(max(0, current - 1))
        changed = True
        break
    if not changed:
        return
    with open(SHOP_CSV, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(items)

def get_user_purchases(chat_id, user_id):
    group_data = load_group_attempts(chat_id)
    user_id_str = str(user_id)
    if user_id_str not in group_data['users']:
        return {}
    return group_data['users'][user_id_str].get('shop_purchases', {})

def get_user_coins(chat_id, user_id):
    """ Utility to fetch user's coins in current group. """
    group_data = load_group_attempts(chat_id)
    user_data = group_data['users'].get(str(user_id), {})
    return int(user_data.get('coins', 0))

def init_shop_file():
    shop_dir = os.path.dirname(SHOP_CSV)
    if shop_dir and not os.path.exists(shop_dir):
        try:
            os.makedirs(shop_dir, exist_ok=True)
        except Exception:
            return
    if not os.path.exists(SHOP_CSV):
        with open(SHOP_CSV, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=['shop_item_id', 'card_id', 'stock', 'max_per_user', 'price'])
            writer.writeheader()

init_shop_file()

def get_group_total_xp(chat_id):
    group_dir = get_group_dir(chat_id)
    total_xp = 0
    if not os.path.exists(group_dir):
        return 0
    for filename in os.listdir(group_dir):
        if filename.endswith("_cards.csv"):
            path = os.path.join(group_dir, filename)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        xp = int(row.get('xp', 0))
                        count = int(row.get('count', 1))
                        total_xp += xp * count
            except Exception:
                continue
    return total_xp

def get_user_total_xp(chat_id, user_id):
    collection = load_user_collection(chat_id, user_id)
    return sum(int(card.get('xp', 0)) * int(card.get('count', 1)) for card in collection)

def get_all_users_ranking(chat_id):
    group_dir = get_group_dir(chat_id)
    rankings = []
    if not os.path.exists(group_dir):
        return []
    for filename in os.listdir(group_dir):
        if filename.endswith("_info.json"):
            u_id = filename.split('_')[0]
            u_info = get_user_info(chat_id, u_id)
            xp = get_user_total_xp(chat_id, u_id)
            if xp > 0:
                name = u_info.get('first_name', 'Игрок')
                rankings.append((name, xp, str(u_id)))
    return sorted(rankings, key=lambda x: x[1], reverse=True)

def get_all_groups_ranking():
    rankings = []
    if not os.path.exists(DATA_DIR):
        return []
    for g_id in os.listdir(DATA_DIR):
        path = os.path.join(DATA_DIR, g_id)
        if os.path.isdir(path):
            xp = get_group_total_xp(g_id)
            if xp > 0:
                title = get_group_title(g_id)
                rankings.append((title, xp, str(g_id)))
    return sorted(rankings, key=lambda x: x[1], reverse=True)

def main_menu_markup():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    btn_coll = types.KeyboardButton('🗂 Моя коллекция')
    btn_shop = types.KeyboardButton('🛒 Магазин')
    btn_top = types.KeyboardButton('🏆 ТОП')
    btn_craft = types.KeyboardButton('🛠 Крафт')
    markup.row(btn_coll, btn_shop)
    markup.row(btn_top, btn_craft)
    return markup

@bot.message_handler(commands=['start'])
def start_handler(message):
    bot.reply_to(message,
        "Привет! Это бот раздающий карты из вселенной Undertale.\n"
        "/card — вытянуть карту\n"
        "Информация о пользователе и его коллекции хранятся отдельно для каждой группы."
    )

@bot.message_handler(commands=['card'])
def card_handler(message):
    chat_id = str(message.chat.id)
    user = message.from_user
    user_id = str(user.id)
    save_group_info(message)
    ensure_cards_csv()
    ensure_group_dirs(chat_id)
    ensure_group_attempts(chat_id)
    save_user_info(chat_id, user)
    group_data = load_group_attempts(chat_id)
    left, wait = can_attempt(group_data, user_id)
    if left == 0:
        mins = wait // 60
        secs = wait % 60
        bot.reply_to(message, f"❌ У вас закончились попытки. Следующая через {mins} мин {secs} сек.")
        return

    cards = load_cards()
    card = choose_card(cards)
    if not card:
        bot.reply_to(message, "⚠️ Ошибка: не найдено подходящих карт в пуле.")
        return

    add_card_to_user_csv(chat_id, user_id, card)
    if user_id not in group_data['users']:
        group_data['users'][user_id] = {
            'attempts_left': AUTO_ATTEMPT_LIMIT,
            'last_attempt_time': 0,
            'coins': 0,
            'shop_purchases': {}
        }
    
    # 1. Получаем редкость карты
    rarity = card.get('rarity', 'Common').strip()
    
    # 2. Определяем количество монет в зависимости от редкости
    rarity_lower = rarity.lower()
    if rarity_lower == 'common' or rarity_lower == 'обычная':
        coins_reward = random.randint(1, 50)
    elif rarity_lower == 'uncommon' or rarity_lower == 'необычная':
        coins_reward = random.randint(1, 100)
    elif rarity_lower == 'rare' or rarity_lower == 'редкая':
        coins_reward = random.randint(50, 150)
    elif rarity_lower == 'epic' or rarity_lower == 'эпическая':
        coins_reward = random.randint(100, 200)
    elif rarity_lower == 'legendary' or rarity_lower == 'легендарная':
        coins_reward = random.randint(150, 500)
    else:
        # Резервный вариант на случай, если редкость не распознана
        coins_reward = random.randint(1, 50)

    # 3. Начисляем монеты
    current_coins = group_data['users'][user_id].get('coins', 0)
    group_data['users'][user_id]['coins'] = current_coins + coins_reward

    update_attempt(group_data, user_id)
    save_group_attempts(chat_id, group_data)
    
    new_balance = group_data['users'][user_id]['coins']
    emoji = RARITY_EMOJIS.get(rarity, "✨")
        
    # 4. Обновляем подпись к картинке с новой информацией о монетах
    caption = (
        f"🎁 <b>{user.first_name}</b>, вам выпала карта!\n\n"
        f"🃏 <b>{card['name']}</b>\n"
        f"{emoji} Редкость: <b>{rarity}</b>\n"
        f"⭐ XP: <b>{card['xp']}</b>\n"
        f"📚 Коллекция: <b>{card['collection']}</b>\n"
        f"🌳 Локация: <b>{card['location']}</b>\n\n"
        f"💰 Начислено монет: <b>{coins_reward}</b>!\n"
        f"👛 Ваш баланс: <b>{new_balance}</b> монеток."
    )
    photo = get_safe_card_image(card)
    try:
        # Отправляем фото и сохраняем ответ в переменную sent_msg
        sent_msg = bot.send_photo(chat_id, photo, caption=caption, parse_mode='HTML')
        # Передаем это сообщение в очередь на удаление через 30 минут (1800 секунд)
        schedule_deletion(sent_msg, delay=1800)
    except Exception:
        bot.reply_to(message, f"⚠️ Ошибка загрузки фото, но карта и монета получены!\n\n{caption}", parse_mode='HTML')


@bot.message_handler(commands=['collection'])
def collection_handler(message):
    try:
        save_group_info(message)
        show_collection_page(message.chat.id, message.from_user.id, 0)
    except Exception as e:
        print(f"Ошибка в collection_handler: {e}")

def show_collection_page(chat_id, user_id, index, message_id=None):
    cards = load_user_collection_safe(chat_id, user_id)
    if not cards:
        msg_text = "🗄 <b>Твоя коллекция пуста!</b>\nИспользуй /card чтобы получить первую карту."
        if message_id:
            bot.edit_message_text(msg_text, chat_id, message_id, parse_mode='HTML')
        else:
            bot.send_message(chat_id, msg_text, parse_mode='HTML')
        return
    if index < 0: index = len(cards) - 1
    if index >= len(cards): index = 0
    card = cards[index]
    total = len(cards)
    caption = (
        f"🗂 <b>Твоя коллекция</b> [{index + 1}/{total}]\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🃏 Имя: <b>{card.get('name', '???')}</b>\n"
        f"✨ Редкость: <code>{card.get('rarity', 'Обычная')}</code>\n"
        f"🌳 Локация: <code>{card.get('location', 'RUINS')}</code>\n"
        f"⭐ Опыт: <code>{card.get('xp', 0)} XP</code>\n"
        f"📦 В наличии: {card.get('count', 1)} шт.\n"
        f"━━━━━━━━━━━━━━━━━━"
    )
    markup = types.InlineKeyboardMarkup(row_width=3)
    btn_prev = types.InlineKeyboardButton("⬅️", callback_data=f"coll_prev_{index}")
    btn_num = types.InlineKeyboardButton(f"{index + 1}/{total}", callback_data="coll_ignore")
    btn_next = types.InlineKeyboardButton("➡️", callback_data=f"coll_next_{index}")
    btn_close = types.InlineKeyboardButton("❌ Закрыть", callback_data="coll_close")
    markup.add(btn_prev, btn_num, btn_next)
    markup.add(btn_close)
    photo = get_safe_card_image(card)
    try:
        if message_id:
            try:
                bot.edit_message_media(
                    media=types.InputMediaPhoto(photo, caption=caption, parse_mode='HTML'),
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=markup
                )
            except Exception:
                pass
        else:
            sent_msg = bot.send_photo(chat_id, photo, caption=caption, reply_markup=markup, parse_mode='HTML')
            schedule_deletion(sent_msg, delay=1800) # Коллекция тоже сотрется через полчаса!
    except Exception:
        bot.send_message(chat_id, "⚠️ Ошибка отображения карты. Проверь базу данных!")

@bot.callback_query_handler(func=lambda call: call.data.startswith('coll_'))
def collection_callback(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    data = call.data.split('_')
    if data[1] == 'close':
        bot.delete_message(chat_id, call.message.message_id)
        return
    if data[1] == 'ignore':
        bot.answer_callback_query(call.id)
        return
    current_index = int(data[2])
    if data[1] == 'prev':
        new_index = current_index - 1
    else:
        new_index = current_index + 1
    show_collection_page(chat_id, user_id, new_index, call.message.message_id)
    bot.answer_callback_query(call.id)

def trade_card_caption(card, owner_text=None):
    c = card
    tx = ""
    if owner_text:
        tx += f"{owner_text}\n"
    tx += (
        f"🃏 <b>{c['name']}</b> (x{c.get('count',1)})\n"
        f"ID: <code>{c['id']}</code>\n"
        f"✨ Редкость: <b>{c['rarity'].upper()}</b>\n"
        f"⭐ XP: <b>{c['xp']}</b>\n"
        f"📚 Коллекция: <b>{c['collection']}</b>"
        f"🌳 Локация: <b>{c['location']}</b>"
    )
    return tx

def get_trade_markup_step_offer(trade_id, idx):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("⬅️", callback_data=f"tr_prev_offer_{trade_id}_{idx}"),
               types.InlineKeyboardButton("➡️", callback_data=f"tr_next_offer_{trade_id}_{idx}"))
    markup.add(types.InlineKeyboardButton("✅ Выбрать", callback_data=f"tr_pick_offer_{trade_id}_{idx}"))
    markup.add(types.InlineKeyboardButton("❌ Отмена", callback_data=f"tr_cancel_{trade_id}"))
    return markup

def get_trade_markup_step_target(trade_id, idx):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("⬅️", callback_data=f"tr_prev_target_{trade_id}_{idx}"),
               types.InlineKeyboardButton("➡️", callback_data=f"tr_next_target_{trade_id}_{idx}"))
    markup.add(types.InlineKeyboardButton("✅ Выбрать", callback_data=f"tr_pick_target_{trade_id}_{idx}"))
    markup.add(types.InlineKeyboardButton("❌ Отказаться", callback_data=f"tr_cancel_{trade_id}"))
    return markup

def get_trade_confirm_markup(trade_id, confirm_type):
    markup = types.InlineKeyboardMarkup()
    if confirm_type == "final":
        markup.add(types.InlineKeyboardButton("✅ Завершить обмен", callback_data=f"tr_final_confirm_{trade_id}"))
        markup.add(types.InlineKeyboardButton("❌ Отменить", callback_data=f"tr_cancel_{trade_id}"))
    return markup

@bot.message_handler(commands=['trade'])
def trade_command(message):
    if not hasattr(message, "reply_to_message") or not message.reply_to_message:
        bot.reply_to(message, "❌ Эту команду используйте только в ответ на сообщение другого игрока.")
        return
    offerer_id = str(message.from_user.id)
    target_id = str(message.reply_to_message.from_user.id)
    chat_id = str(message.chat.id)
    if offerer_id == target_id:
        bot.reply_to(message, "❌ Нельзя обмениваться с самим собой.")
        return
    offerer_collection = load_user_collection(chat_id, offerer_id)
    if not offerer_collection:
        bot.reply_to(message, "❌ У вас нет карт для обмена.")
        return

    trade_id = str(uuid.uuid4())
    pending_trades[trade_id] = {
        'chat_id': chat_id,
        'offerer_id': offerer_id,
        'target_id': target_id,
        'step': 'SELECT_OFFERER',
        'offerer_card_idx': 0,
        'target_card_idx': 0,
        'offerer_card': None,
        'target_card': None,
    }
    card = offerer_collection[0]
    photo = get_safe_card_image(card)
    bot.send_photo(
        chat_id,
        photo,
        caption=(f"Шаг 1️⃣: <b>Выбор карты для обмена</b>\n"
                 f"Только <a href='tg://user?id={offerer_id}'>{get_user_info(chat_id, offerer_id).get('first_name', 'Игрок')}</a> выбирает карту.\n\n"
                 f"{trade_card_caption(card, 'Ваша карта для обмена:')}"),
        parse_mode='HTML',
        reply_markup=get_trade_markup_step_offer(trade_id, 0)
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('tr_'))
def trade_callbacks(call):
    data = call.data.split('_')
    if len(data) < 4:
        bot.answer_callback_query(call.id, "Ошибка данных обмена")
        return
    chat_id = str(call.message.chat.id)
    act = data[1]
    role = data[2]
    trade_id = data[3]
    idx = int(data[4]) if len(data) > 4 and data[4].isdigit() else 0
    trade = pending_trades.get(trade_id)
    if not trade or trade.get('chat_id') != chat_id:
        bot.answer_callback_query(call.id, "❌ Сделка неактивна", show_alert=True)
        return
    offerer_id = trade['offerer_id']
    target_id = trade['target_id']
    offerer_collection = load_user_collection(chat_id, offerer_id)
    target_collection = load_user_collection(chat_id, target_id)
    if act == 'cancel':
        try:
            bot.edit_message_caption(
                chat_id=chat_id,
                message_id=call.message.message_id,
                caption="🚫 Обмен отменён.",
                parse_mode='HTML',
                reply_markup=None
            )
        except Exception:
            pass
        pending_trades.pop(trade_id, None)
        bot.answer_callback_query(call.id, "Вы отменили обмен.")
        return

    if trade['step'] == 'SELECT_OFFERER':
        if int(call.from_user.id) != int(offerer_id):
            bot.answer_callback_query(call.id, "Только инициатор может выбирать!", show_alert=True)
            return
        if act == 'prev' and role == 'offer':
            idx = (trade['offerer_card_idx'] - 1) % len(offerer_collection)
            trade['offerer_card_idx'] = idx
            card = offerer_collection[idx]
            photo = get_safe_card_image(card)
            try:
                bot.edit_message_media(
                    chat_id=chat_id,
                    message_id=call.message.message_id,
                    media=types.InputMediaPhoto(photo, caption=(
                        f"Шаг 1️⃣: <b>Выбор карты для обмена</b>\n"
                        f"Только <a href='tg://user?id={offerer_id}'>{get_user_info(chat_id, offerer_id).get('first_name', 'Игрок')}</a> выбирает карту.\n\n"
                        f"{trade_card_caption(card, 'Ваша карта для обмена:')}"
                    ), parse_mode='HTML'),
                    reply_markup=get_trade_markup_step_offer(trade_id, idx)
                )
            except Exception:
                pass
            bot.answer_callback_query(call.id)
            return
        if act == 'next' and role == 'offer':
            idx = (trade['offerer_card_idx'] + 1) % len(offerer_collection)
            trade['offerer_card_idx'] = idx
            card = offerer_collection[idx]
            photo = get_safe_card_image(card)
            try:
                bot.edit_message_media(
                    chat_id=chat_id,
                    message_id=call.message.message_id,
                    media=types.InputMediaPhoto(photo, caption=(
                        f"Шаг 1️⃣: <b>Выбор карты для обмена</b>\n"
                        f"Только <a href='tg://user?id={offerer_id}'>{get_user_info(chat_id, offerer_id).get('first_name', 'Игрок')}</a> выбирает карту.\n\n"
                        f"{trade_card_caption(card, 'Ваша карта для обмена:')}"
                    ), parse_mode='HTML'),
                    reply_markup=get_trade_markup_step_offer(trade_id, idx)
                )
            except Exception:
                pass
            bot.answer_callback_query(call.id)
            return
        if act == 'pick' and role == 'offer':
            idx = trade['offerer_card_idx']
            card = offerer_collection[idx]
            trade['offerer_card'] = card
            trade['step'] = 'SELECT_TARGET'
            mention = ""
            tgt_info = get_user_info(chat_id, target_id)
            if tgt_info.get("username"):
                mention = f"@{tgt_info['username']}"
            elif tgt_info.get("first_name"):
                mention = f"<a href='tg://user?id={target_id}'>{tgt_info['first_name']}</a>"
            else:
                mention = f"<a href='tg://user?id={target_id}'>игрок</a>"
            t_card = target_collection[0]
            t_photo = get_safe_card_image(t_card)
            sent = bot.send_photo(
                chat_id,
                t_photo,
                caption=(
                    f"Шаг 2️⃣: <b>Теперь выбор за {mention}</b>\n\n"
                    f"Участник <a href='tg://user?id={offerer_id}'>{get_user_info(chat_id, offerer_id).get('first_name','игрок')}</a> предложил для обмена:\n"
                    f"{trade_card_caption(card, 'Карточка:')}\n\n"
                    f"{mention}, выберите свою карту для передачи:"
                ),
                parse_mode='HTML',
                reply_markup=get_trade_markup_step_target(trade_id, 0)
            )
            trade['target_card_idx'] = 0
            trade['target_message'] = sent.message_id
            try:
                bot.delete_message(chat_id, call.message.message_id)
            except Exception:
                pass
            bot.answer_callback_query(call.id)
            return

    if trade['step'] == 'SELECT_TARGET':
        if int(call.from_user.id) != int(target_id):
            bot.answer_callback_query(call.id, "Только второй игрок выбирает!", show_alert=True)
            return
        if act == 'prev' and role == 'target':
            idx = (trade['target_card_idx'] - 1) % len(target_collection)
            trade['target_card_idx'] = idx
            card = target_collection[idx]
            photo = get_safe_card_image(card)
            offerer_card = trade['offerer_card']
            mention = f"<a href='tg://user?id={target_id}'>{get_user_info(chat_id, target_id).get('first_name', 'игрок')}</a>"
            try:
                bot.edit_message_media(
                    chat_id=chat_id,
                    message_id=trade['target_message'],
                    media=types.InputMediaPhoto(photo, caption=(
                        f"Шаг 2️⃣: <b>Теперь выбор за {mention}</b>\n\n"
                        f"Отправитель предложил карту:\n"
                        f"{trade_card_caption(offerer_card, 'Карточка:')}\n\n"
                        f"{mention}, выберите вашу карту для передачи:"
                    ), parse_mode='HTML'),
                    reply_markup=get_trade_markup_step_target(trade_id, idx)
                )
            except Exception:
                pass
            bot.answer_callback_query(call.id)
            return
        if act == 'next' and role == 'target':
            idx = (trade['target_card_idx'] + 1) % len(target_collection)
            trade['target_card_idx'] = idx
            card = target_collection[idx]
            photo = get_safe_card_image(card)
            offerer_card = trade['offerer_card']
            mention = f"<a href='tg://user?id={target_id}'>{get_user_info(chat_id, target_id).get('first_name', 'игрок')}</a>"
            try:
                bot.edit_message_media(
                    chat_id=chat_id,
                    message_id=trade['target_message'],
                    media=types.InputMediaPhoto(photo, caption=(
                        f"Шаг 2️⃣: <b>Теперь выбор за {mention}</b>\n\n"
                        f"Отправитель предложил карту:\n"
                        f"{trade_card_caption(offerer_card, 'Карточка:')}\n\n"
                        f"{mention}, выберите вашу карту для передачи:"
                    ), parse_mode='HTML'),
                    reply_markup=get_trade_markup_step_target(trade_id, idx)
                )
            except Exception:
                pass
            bot.answer_callback_query(call.id)
            return
        if act == 'pick' and role == 'target':
            idx = trade['target_card_idx']
            card = target_collection[idx]
            trade['target_card'] = card
            trade['step'] = 'FINAL_CONFIRM'
            offerer_card = trade['offerer_card']
            offer_info = get_user_info(chat_id, offerer_id)
            target_info = get_user_info(chat_id, target_id)
            offerer_mention = (f"@{offer_info['username']}" if offer_info.get("username")
                               else f"<a href='tg://user?id={offerer_id}'>{offer_info.get('first_name', 'игрок')}</a>")
            target_mention = (f"@{target_info['username']}" if target_info.get("username")
                              else f"<a href='tg://user?id={target_id}'>{target_info.get('first_name', 'игрок')}</a>")
            txt = (
                f"<b>Итоги обмена</b>:\n\n"
                f"🔵 {offerer_mention} отдаёт:\n{trade_card_caption(offerer_card)}\n\n"
                f"🟡 {target_mention} отдаёт:\n{trade_card_caption(card)}\n\n"
                f"{offerer_mention}, подтвердите финальный обмен!"
            )
            bot.send_message(
                chat_id,
                txt,
                parse_mode='HTML',
                reply_markup=get_trade_confirm_markup(trade_id, "final")
            )
            bot.answer_callback_query(call.id)
            return
    if trade['step'] == 'FINAL_CONFIRM':
        if int(call.from_user.id) != int(offerer_id):
            bot.answer_callback_query(call.id, "Только инициатор может подтвердить обмен!", show_alert=True)
            return
        if act == "final" and role == "confirm":
            offerer_card = trade['offerer_card']
            target_card = trade['target_card']
            if not offerer_card or not target_card:
                bot.answer_callback_query(call.id, "Ошибка обмена.", show_alert=True)
                pending_trades.pop(trade_id, None)
                return
            def has_card(coll, c):
                for item in coll:
                    if str(item['id']) == str(c['id']) and int(item.get('count', 1)) >= 1:
                        return True
                return False
            fresh_offerer = load_user_collection(chat_id, offerer_id)
            fresh_target = load_user_collection(chat_id, target_id)
            if not has_card(fresh_offerer, offerer_card) or not has_card(fresh_target, target_card):
                bot.send_message(chat_id, "❌ Карты уже нет у одного из участников. Сделка отменена.")
                pending_trades.pop(trade_id, None)
                return
            remove_card_from_user_csv(chat_id, offerer_id, offerer_card['id'])
            remove_card_from_user_csv(chat_id, target_id, target_card['id'])
            add_card_to_user_csv(chat_id, offerer_id, target_card)
            add_card_to_user_csv(chat_id, target_id, offerer_card)
            offerer_mention = f"<a href='tg://user?id={offerer_id}'>{get_user_info(chat_id, offerer_id).get('first_name', 'игрок')}</a>"
            target_mention = f"<a href='tg://user?id={target_id}'>{get_user_info(chat_id, target_id).get('first_name', 'игрок')}</a>"
            bot.send_message(
                chat_id,
                f"🎉 Обмен завершён!\n\n{offerer_mention} получил <b>{target_card['name']}</b>.\n{target_mention} получил <b>{offerer_card['name']}</b>.",
                parse_mode='HTML'
            )
            pending_trades.pop(trade_id, None)
            bot.answer_callback_query(call.id, "Обмен выполнен!")
            return
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith(('prev_', 'next_', 'search_')))
def callback_page(call):
    data = call.data.split('_')
    action = data[0]
    owner_id = data[1]
    if str(call.from_user.id) != owner_id:
        bot.answer_callback_query(call.id, "Это не ваша коллекция!", show_alert=True)
        return
    chat_id = str(call.message.chat.id)
    if action == 'search':
        msg = bot.send_message(chat_id, "🔍 Введите имя персонажа для поиска:")
        bot.register_next_step_handler(msg, process_search_step, owner_id)
        bot.answer_callback_query(call.id)
        return
    try:
        current_index = int(data[2])
    except Exception:
        current_index = 0
    query = unquote("_".join(data[3:])) if len(data) > 3 else None
    cards_list = load_user_collection(chat_id, owner_id)
    if query:
        cards_list = [c for c in cards_list if query.lower() in str(c.get('name', '')).lower()]
    user_info = get_user_info(chat_id, owner_id)
    if not cards_list:
        bot.answer_callback_query(call.id, "Коллекция пуста.", show_alert=True)
        return
    if action == 'next':
        new_index = (current_index + 1) % len(cards_list)
    else:
        new_index = (current_index - 1) % len(cards_list)
    send_card_page(chat_id, owner_id, cards_list, new_index, call.message.message_id, user_info, query)
    bot.answer_callback_query(call.id)

@bot.message_handler(commands=['attempts'])
def attempts_handler(message):
    chat_id = str(message.chat.id)
    user_id = str(message.from_user.id)
    ensure_group_attempts(chat_id)
    group_data = load_group_attempts(chat_id)
    left, wait = can_attempt(group_data, user_id)
    if left > 0:
        bot.reply_to(message, f"У вас осталось {left} попыток.")
    else:
        mins = wait // 60
        secs = wait % 60
        bot.reply_to(message, f"У вас не осталось попыток. Следующая через {mins} мин {secs} сек.")

@bot.message_handler(commands=['craft'])
def craft_handler(message):
    markup = types.InlineKeyboardMarkup()
    for loc, data in RECYCLE_RULES.items():
        if data['type'] == 'attempts':
            btn_text = f"♻️ {loc}: {data['count']} карт ➡️ +{data['reward']} 🔋"
        else:
            btn_text = f"💎 {loc}: {data['count']} карт ➡️ Карта {data['reward']} ✨"
        markup.add(types.InlineKeyboardButton(btn_text, callback_data=f"rcy_{loc}"))
    bot.send_message(message.chat.id, "<b>Инженерная машина RUINS</b>\nЗдесь можно переработать только ПОВТОРКИ (оригинал останется у вас).",
                     reply_markup=markup, parse_mode='HTML')

@bot.callback_query_handler(func=lambda call: call.data.startswith('rcy_'))
def craft_callback(call):
    rarity_key = call.data.split('_')[1]
    success, text = recycle_cards(call.message.chat.id, call.from_user.id, rarity_key)
    if not success:
        bot.answer_callback_query(call.id, text, show_alert=True)
    else:
        bot.answer_callback_query(call.id, "Успешно!")
        try:
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode='HTML')
        except Exception:
            pass

@bot.message_handler(commands=['shop'])
def shop_handler(message):
    save_group_info(message)
    items = load_shop_items()
    all_cards = load_cards()
    chat_id = str(message.chat.id)
    user_id = str(message.from_user.id)
    if not items:
        bot.reply_to(message, "🛒 Магазин сейчас пуст.")
        return

    # Получаем баланс пользователя (монеты) для показа
    coins = get_user_coins(chat_id, user_id)
    coins_text = f"\n👛 <b>Ваш баланс:</b> <b>{coins} монет</b>\n" if coins > 0 else "\n"

    markup = types.InlineKeyboardMarkup(row_width=2)
    shop_logo = "https://i.ibb.co.com/hRP6pC5h/image.png"
    for item in items:
        card = next((c for c in all_cards if str(c['id']) == item['card_id']), None)
        # Показываем эмодзи и редкость возле имени персонажа
        if card:
            rare = card.get('rarity', 'Common')
            emoji = RARITY_EMOJIS.get(rare, '')
            btn = types.InlineKeyboardButton(f"{emoji} {card['name']}", callback_data=f"shop_view_{item['shop_item_id']}")
            markup.add(btn)
    caption = ("🏪 <b>МАГАЗИН КАРТ</b>\n"
               f"{coins_text}\n"
               "Выберите персонажа, чтобы узнать подробности и купить его:")
    bot.send_photo(message.chat.id, shop_logo, caption=caption, reply_markup=markup, parse_mode='HTML')

@bot.callback_query_handler(func=lambda call: call.data.startswith('shop_'))
def shop_callback_handler(call):
    chat_id = str(call.message.chat.id)
    user_id = str(call.from_user.id)
    data = call.data.split('_')
    action = data[1]
    item_id = data[2]
    items = load_shop_items()
    item = next((i for i in items if i['shop_item_id'] == item_id), None)
    all_cards = load_cards()
    if not item:
        bot.answer_callback_query(call.id, "Товар исчез из магазина!")
        return
    card = next((c for c in all_cards if str(c['id']) == item['card_id']), None)
    photo = get_safe_card_image(card) if card else "https://i.imgur.com/Zf6m6Xv.png"
    if action == "view":
        user_purchases = get_user_purchases(chat_id, user_id)
        bought = int(user_purchases.get(item_id, 0))
        # Получаем баланс и эмодзи
        coins = get_user_coins(chat_id, user_id)
        rare = card.get('rarity', 'Common') if card else 'Common'
        emoji = RARITY_EMOJIS.get(rare, '')
        caption = (
            f"🃏 <b>КУПИТЬ ПЕРСОНАЖА</b>\n\n"
            f"Имя: {emoji} <b>{card['name']}</b>\n"
            f"Редкость: {emoji} <b>{rare}</b>\n"
            f"Локация: <b>{card['location']}</b>\n"
            f"Цена: 💰 <b>{item['price']} монет</b>\n"
            f"В наличии: <b>{item['stock']} шт.</b>\n"
            f"Ваш лимит: <b>{bought}/{item['max_per_user']}</b>\n"
            f"👛 Ваш баланс: <b>{coins} монет</b>\n\n"
            f"Желаете приобрести эту карту?"
        )
        markup = types.InlineKeyboardMarkup()
        btn_buy = types.InlineKeyboardButton("✅ Купить", callback_data=f"shop_confirm_{item_id}")
        btn_cancel = types.InlineKeyboardButton("❌ Отказаться", callback_data=f"shop_cancel_{item_id}")
        markup.row(btn_buy, btn_cancel)
        bot.edit_message_media(
            media=types.InputMediaPhoto(photo, caption=caption, parse_mode='HTML'),
            chat_id=chat_id,
            message_id=call.message.message_id,
            reply_markup=markup
        )
    elif action == "confirm":
        group_data = load_group_attempts(chat_id)
        user_stats = group_data['users'].get(user_id, {'coins': 0, 'shop_purchases': {}})
        user_coins = user_stats.get('coins', 0)
        price = int(item['price'])
        user_purchases = user_stats.get('shop_purchases', {})
        bought = int(user_purchases.get(item_id, 0))
        if user_coins < price:
            bot.answer_callback_query(call.id, "❌ Недостаточно монет!", show_alert=True)
            return
        if int(item['stock']) <= 0:
            bot.answer_callback_query(call.id, "❌ Товар закончился!", show_alert=True)
            return
        if bought >= int(item['max_per_user']):
            bot.answer_callback_query(call.id, "❌ Вы уже купили максимум!", show_alert=True)
            return
        group_data['users'][user_id]['coins'] -= price
        user_purchases[item_id] = bought + 1
        group_data['users'][user_id]['shop_purchases'] = user_purchases
        update_shop_stock(item_id)
        add_card_to_user_csv(chat_id, user_id, card)
        save_group_attempts(chat_id, group_data)
        bot.answer_callback_query(call.id, "🎉 Покупка успешна!")
        bot.edit_message_caption(
            f"✅ Вы успешно купили карту <b>{card['name']}</b> за {price} монет!",
            chat_id, call.message.message_id, parse_mode='HTML'
        )
    elif action == "cancel":
        bot.answer_callback_query(call.id)
        shop_logo = "https://i.ibb.co.com/hRP6pC5h/image.png"
        markup = types.InlineKeyboardMarkup(row_width=2)
        for shop_item in items:
            card_item = next((c for c in all_cards if str(c['id']) == shop_item['card_id']), None)
            if card_item:
                emoji = RARITY_EMOJIS.get(card_item.get('rarity', 'Common'), '')
                btn = types.InlineKeyboardButton(f"{emoji} {card_item['name']}", callback_data=f"shop_view_{shop_item['shop_item_id']}")
                markup.add(btn)
        coins = get_user_coins(chat_id, user_id)
        coins_text = f"\n👛 <b>Ваш баланс:</b> <b>{coins} монет</b>\n" if coins > 0 else "\n"
        caption = ("🏪 <b>МАГАЗИН КАРТ</b>\n"
                   f"{coins_text}\n"
                   "Выберите персонажа, чтобы узнать подробности и купить его:")
        try:
            bot.edit_message_media(
                media=types.InputMediaPhoto(shop_logo, caption=caption, parse_mode='HTML'),
                chat_id=chat_id,
                message_id=call.message.message_id,
                reply_markup=markup
            )
        except Exception:
            pass

# Новый код для красивого профиля с аватаркой, ником, количеством карт, уникальных карт, балансом и опытом
@bot.message_handler(commands=['profile'])
def profile_handler(message):
    user_id = str(message.from_user.id)
    chat_id = str(message.chat.id)
    user = message.from_user

    # Счетчик опыта и монет основан на текущей группе!
    group_data = load_group_attempts(chat_id)
    user_data = group_data['users'].get(user_id, {})
    coins = int(user_data.get('coins', 0))
    xp = get_user_total_xp(chat_id, user_id)

    # Получение коллекции пользователя
    collection = load_user_collection(chat_id, user_id)
    unique_card_ids = set()
    total_card_count = 0
    for card in collection:
        unique_card_ids.add(card.get('id'))
        try:
            total_card_count += int(card.get('count', 1))
        except Exception:
            total_card_count += 1
    unique_count = len(unique_card_ids)

    # Получение общего числа уникальных карт в боте для статистики
    if isinstance(ALL_CARDS, list) and ALL_CARDS:
        total_unique_cards = len(ALL_CARDS)
    elif isinstance(ALL_CARDS_BY_ID, dict) and ALL_CARDS_BY_ID:
        total_unique_cards = len(ALL_CARDS_BY_ID)
    else:
        total_unique_cards = 0

    # Определяем титул пользователя
    if unique_count >= total_unique_cards and total_unique_cards > 0:
        title = "Владелец полной коллекции"
    elif unique_count >= 500:
        title = "Легенда"
    elif unique_count >= 350:
        title = "Охотник за карточками"
    elif unique_count >= 200:
        title = "Завсегдатай"
    elif unique_count >= 100:
        title = "Коллекционер"
    elif unique_count >= 10:
        title = "Увлечённый игрок"
    else:
        title = "Новичок"

    # Пробуем получить ссылку на аватар пользователя
    default_avatar = "https://i.imgur.com/Zf6m6Xv.png"
    photo_url = None

    try:
        photos = bot.get_user_profile_photos(user.id, limit=1)
        if photos.total_count > 0:
            # Получить ссылку по file_id аватарки через get_file
            file_id = photos.photos[0][0].file_id
            file_info = bot.get_file(file_id)
            # Сформировать прямую ссылку на файл
            photo_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_info.file_path}"
    except Exception:
        photo_url = None
    if not photo_url:
        photo_url = default_avatar

    # Сборка текста профиля
    lines = [
        f"⭐️ <b>Профиль игрока</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🙎‍♂️ Ник: <b>{user.first_name}</b>" + (f" (@{user.username})" if user.username else ""),
        f"🆔 ID: <code>{user_id}</code>",
        f"🏷 Титул: <b>{title}</b>",
        f"💳 Уникальных карт: <b>{unique_count}</b> из <b>{total_unique_cards}</b>",
        f"🗃️ Всего карт: <b>{total_card_count}</b>",
        f"💰 Монет: <b>{coins}</b>",
        f"⭐️ Опыт: <b>{xp}</b>"
    ]
    profile_text = "\n".join(lines)

    try:
        sent = bot.send_photo(
            chat_id,
            photo_url,
            caption=profile_text,
            parse_mode="HTML"
        )
        schedule_deletion(sent, delay=1800)
    except Exception:
        bot.send_message(chat_id, profile_text, parse_mode="HTML")

@bot.message_handler(commands=['antispam'], func=lambda message: message.chat.type in ['group', 'supergroup'])
def toggle_antispam_command(message):
    chat_id = str(message.chat.id)
    user_id = message.from_user.id
    
    try:
        # 1. Проверяем права пользователя в Telegram чате
        member = bot.get_chat_member(chat_id, user_id)
        if member.status not in ['administrator', 'creator']:
            bot.reply_to(message, "❌ Эта команда доступна только <b>администраторам</b> группы.", parse_mode="HTML")
            return
            
        # 2. Загружаем текущие данные группы
        group_data = load_group_attempts(chat_id)
        
        # Если структуры пользователей еще нет (хотя должна быть), инициализируем базовые поля
        if 'users' not in group_data:
            group_data['users'] = {}
            
        # 3. Переключаем статус (если настройки не было, по умолчанию она была True, значит станет False)
        current_status = group_data.get('antispam_enabled', True)
        new_status = not current_status
        group_data['antispam_enabled'] = new_status
        
        # 4. Сохраняем обновленный конфиг группы
        save_group_attempts(chat_id, group_data)
        
        # 5. Красивый ответ в чат
        if new_status:
            response_text = "🟢 <b>Антиспам ВКЛЮЧЕН!</b>\nТеперь бот будет автоматически очищать свои сообщения (карты, профили) через 30 минут, чтобы не засорять чат."
        else:
            response_text = "🔴 <b>Антиспам ВЫКЛЮЧЕН!</b>\nТеперь сообщения бота будут оставаться в чате навсегда."
            
        bot.reply_to(message, response_text, parse_mode="HTML")
        
    except Exception as e:
        print(f"Ошибка при переключении антиспама: {e}")
        bot.reply_to(message, "❌ Не удалось изменить настройки. Убедитесь, что у бота есть права администратора в этом чате.")
@bot.message_handler(commands=['top'])
def top_command(message):
    send_top_message(message.chat.id, message.from_user.id, "users")
def send_top_message(chat_id, user_id, mode, message_id=None):
    markup = types.InlineKeyboardMarkup()
    if mode == "users":
        rankings = get_all_users_ranking(chat_id)
        user_pos = "Не в топе"
        for i, (name, xp, u_id) in enumerate(rankings, 1):
            if u_id == str(user_id):
                user_pos = f"#{i}"
                break
        text = f"👤 <b>Твое место в группе: {user_pos}</b>\n"
        text += "━━━━━━━━━━━━━━\n"
        text += "🏆 <b>ТОП-10 ИГРОКОВ ГРУППЫ</b>\n\n"
        for i, (name, xp, u_id) in enumerate(rankings[:10], 1):
            medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else f"<b>{i}.</b>"
            text += f"{medal} {name} — <code>{xp} XP</code>\n"
        markup.add(types.InlineKeyboardButton("🌐 ТОП ГРУПП", callback_data="top_mode_groups"))
    else:
        rankings = get_all_groups_ranking()
        group_pos = "Не в топе"
        for i, (title, xp, g_id) in enumerate(rankings, 1):
            if g_id == str(chat_id):
                group_pos = f"#{i}"
                break
        text = f"🌐 <b>Место вашей группы: {group_pos}</b>\n"
        text += "━━━━━━━━━━━━━━\n"
        text += "🏆 <b>ТОП-10 ГРУПП</b>\n\n"
        for i, (title, xp, g_id) in enumerate(rankings[:10], 1):
            medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else f"<b>{i}.</b>"
            is_current = " ✨" if g_id == str(chat_id) else ""
            text += f"{medal} {title} — <b>{xp} XP</b>{is_current}\n"
        markup.add(types.InlineKeyboardButton("👤 ТОП ИГРОКОВ В ГРУППЕ", callback_data="top_mode_users"))
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=markup, parse_mode='HTML')
        except Exception:
            pass
    else:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode='HTML')
@bot.callback_query_handler(func=lambda call: call.data.startswith('top_mode_'))
def top_callback(call):
    mode = call.data.split('_')[2]
    send_top_message(call.message.chat.id, call.from_user.id, mode, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.message_handler(commands=['menu'])
def menu_command(message):
    menu_image = "https://i.ibb.co.com/SDR6BzMz/image.png"
    save_group_info(message)
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🗂 Коллекция", callback_data="main_collection"),
        types.InlineKeyboardButton("🛒 Магазин", callback_data="main_shop"),
        types.InlineKeyboardButton("🏆 ТОП", callback_data="main_top"),
        types.InlineKeyboardButton("🛠 Крафт", callback_data="main_craft")
    )
    caption = "<b>Меню игрока</b>"
    bot.send_photo(
        message.chat.id,
        menu_image,
        caption=caption,
        reply_markup=markup,
        parse_mode="HTML",
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('main_'))
def main_menu_callbacks(call):
    bot.answer_callback_query(call.id)
    fake_msg = call.message
    fake_msg.from_user = call.from_user
    if call.data == "main_collection":
        collection_handler(fake_msg)
    if call.data == "main_card":
        card_handler(fake_msg)
    elif call.data == "main_shop":
        shop_handler(fake_msg)
    elif call.data == "main_top":
        top_command(fake_msg)
    elif call.data == "main_craft":
        craft_handler(fake_msg)

@bot.message_handler(func=lambda message: message.chat.type == 'private')
def forward_to_all_groups(message):
    admin_ids = [8114850571]
    if message.from_user.id not in admin_ids:
        return

    groups_path = os.path.join(BASE_DATA_PATH, "groups.txt")
    os.makedirs(BASE_DATA_PATH, exist_ok=True)
    try:
        with open(groups_path, 'a+', encoding='utf-8') as f:
            f.seek(0)
            group_ids = [int(line.strip()) for line in f if line.strip()]
    except Exception as e:
        bot.reply_to(message, f"Не удалось получить список групп: {e}")
        return

    src_msg = message.reply_to_message if message.reply_to_message else message

    text = src_msg.text or src_msg.caption or ""
    entities = getattr(src_msg, "entities", []) or getattr(src_msg, "caption_entities", [])
    photo = src_msg.photo[-1].file_id if getattr(src_msg, "photo", None) else None
    animation = src_msg.animation.file_id if getattr(src_msg, "animation", None) else None
    document = src_msg.document.file_id if getattr(src_msg, "document", None) else None
    sticker = src_msg.sticker.file_id if getattr(src_msg, "sticker", None) and src_msg.sticker.is_animated == False else None
    video = src_msg.video.file_id if getattr(src_msg, "video", None) else None

    if not (text or photo or animation or document or video):
        bot.reply_to(message, "⚠️ Укажите текст или прикрепите изображение/гиф/документ/видео для рассылки.")
        return

    count = 0
    for chat_id in group_ids:
        try:
            if photo:
                bot.send_photo(
                    chat_id,
                    photo,
                    caption=text if text else "",
                    caption_entities=entities if entities else None,
                    parse_mode=None if entities else "HTML"
                )
            elif animation:
                bot.send_animation(
                    chat_id,
                    animation,
                    caption=text if text else "",
                    caption_entities=entities if entities else None,
                    parse_mode=None if entities else "HTML"
                )
            elif video:
                bot.send_video(
                    chat_id,
                    video,
                    caption=text if text else "",
                    caption_entities=entities if entities else None,
                    parse_mode=None if entities else "HTML"
                )
            elif document:
                bot.send_document(
                    chat_id,
                    document,
                    caption=text if text else "",
                    caption_entities=entities if entities else None,
                    parse_mode=None if entities else "HTML"
                )
            else:
                bot.send_message(
                    chat_id,
                    text,
                    entities=entities if entities else None,
                    parse_mode=None if entities else "HTML"
                )
            count += 1
        except Exception as e:
            pass

    bot.reply_to(message, f"✅ Сообщение разослано в {count} чатов(а).")

@bot.message_handler(content_types=['new_chat_members', 'group_chat_created', 'supergroup_chat_created'])
def new_group_handler(message):
    group_id = message.chat.id
    groups_path = os.path.join(BASE_DATA_PATH, "groups.txt")
    os.makedirs(BASE_DATA_PATH, exist_ok=True)
    try:
        with open(groups_path, 'a+', encoding='utf-8') as f:
            f.seek(0)
            ids = set(line.strip() for line in f if line.strip())
            if str(group_id) not in ids:
                f.write(f"{group_id}\n")
    except Exception:
        pass

@bot.message_handler(func=lambda message: message.chat.type in ['group', 'supergroup'])
def ensure_group_recorded(message):
    group_id = message.chat.id
    groups_path = os.path.join(BASE_DATA_PATH, "groups.txt")
    os.makedirs(BASE_DATA_PATH, exist_ok=True)
    try:
        with open(groups_path, 'a+', encoding='utf-8') as f:
            f.seek(0)
            ids = set(line.strip() for line in f if line.strip())
            if str(group_id) not in ids:
                f.write(f"{group_id}\n")
    except Exception:
        pass

@bot.message_handler(commands=['card'], func=lambda message: message.chat.type in ['group', 'supergroup'])
def group_card_command_add_group(message):
    group_id = message.chat.id
    groups_path = os.path.join(BASE_DATA_PATH, "groups.txt")
    os.makedirs(BASE_DATA_PATH, exist_ok=True)
    try:
        with open(groups_path, 'a+', encoding='utf-8') as f:
            f.seek(0)
            ids = set(line.strip() for line in f if line.strip())
            if str(group_id) not in ids:
                f.write(f"{group_id}\n")
    except Exception:
        pass
    try:
        card_handler(message)
    except Exception:
        pass

def main():
    ensure_system()
    ensure_cards_csv()
    init_shop_file()
    threading.Thread(target=auto_delete_worker, daemon=True).start()
    log("🚀 Бот запущен!")

if __name__ == "__main__":
    try:
        log("--- [STARTING] Попытка запуска бота... ---")
        if load_cards_to_memory():
            main()
            bot.infinity_polling()
    except Exception as e:
        log(f"💥 Критическая ошибка при работе бота: {e}")