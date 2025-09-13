import random
import os
import asyncio
from telethon import TelegramClient
from telethon.tl.types import Channel, Chat, UserStatusOnline, UserStatusRecently, UserStatusLastWeek
from telethon.errors import FloodWaitError, MsgIdDecreaseRetryError
from asyncio import Semaphore
from collections import defaultdict
from datetime import datetime, timedelta

# 📁 Папка з .session файлами
sessions_folder = 'sessions'
semaphore = Semaphore(3)

# ✅ Перевірка активності за останні 7 днів
def is_recent(user):
    status = getattr(user, 'status', None)
    return isinstance(
        status, (UserStatusOnline, UserStatusRecently, UserStatusLastWeek))

async def get_active_users_from_messages(client, chat, limit_messages=500):
    """
    Новый метод: собираем активных пользователей на основе последних сообщений в чате
    """
    print(f"🔍 Збір активних користувачів чату {getattr(chat, 'title', 'Без назви')} через аналіз повідомлень...")
    
    active_users = defaultdict(int)  # user_id: count_of_messages
    user_objects = {}  # user_id: user_object
    
    try:
        async for message in client.iter_messages(chat, limit=limit_messages):
            if message.sender_id and hasattr(message.sender, 'id'):
                active_users[message.sender.id] += 1
                user_objects[message.sender.id] = message.sender
                
    except Exception as e:
        print(f"❌ Помилка при зборі повідомлень: {e}")
        return []
    
    # Сортируем по активности (кто больше писал)
    sorted_users = sorted(active_users.items(), key=lambda x: x[1], reverse=True)
    
    # Берем топ-100 самых активных
    top_active_users = [user_objects[user_id] for user_id, count in sorted_users[:100]]
    
    print(f"✅ Знайдено {len(top_active_users)} активних користувачів з {len(active_users)} унікальних")
    return top_active_users

async def get_active_users_from_participants(client, chat, limit=100):
    """
    Старый метод: получаем участников и фильтруем по статусу
    """
    print(f"🔍 Збір активних користувачів чату {getattr(chat, 'title', 'Без назви')} через статус онлайну...")
    
    try:
        participants = await client.get_participants(chat, limit=limit)
    except Exception as e:
        print(f"❌ Не вдалося отримати учасників: {e}")
        return []
    
    recent_participants = [user for user in participants if is_recent(user)]
    print(f"✅ Знайдено {len(recent_participants)} активних користувачів з {len(participants)} учасників")
    return recent_participants

async def process_chat(client, chat, last_msg, count, user_collection_mode):
    chat_title = getattr(chat, 'title', 'Без назви')
    print(f"\n📨 Обробка чату: {chat_title}")

    # Выбираем метод сбора пользователей
    if user_collection_mode == 1:
        participants = await get_active_users_from_participants(client, chat, 100)
    else:
        participants = await get_active_users_from_messages(client, chat, 500)

    if not participants:
        print("⚠️ Отримано 0 активних користувачів.")
        return

    if len(participants) < count:
        print(
            f"⚠️ Недостатньо активних користувачів ({len(participants)} < {count})"
        )
        return

    selected = random.sample(participants, count)

    # Невидимі теги через zero-width space
    zero_width = '\u200B'
    invisible_tags = ''.join(f'[{zero_width}](tg://user?id={user.id})'
                             for user in selected)

    message = last_msg + ' ' + invisible_tags

    try:
        await client.send_message(chat, message, parse_mode='markdown')
        print(
            f"✅ Повідомлення надіслано з тегами: {[user.id for user in selected]}"
        )
    except FloodWaitError as e:
        print(f"⏳ FloodWait: необхідно почекати {e.seconds} сек.")
        await asyncio.sleep(e.seconds)
        # Повторити спробу після очікування
        try:
            await client.send_message(chat, message, parse_mode='markdown')
            print(
                f"✅ (Після очікування) Повідомлення надіслано з тегами: {[user.id for user in selected]}"
            )
        except Exception as e:
            print(f"❌ Повторна спроба надсилання не вдалася: {e}")
    except Exception as e:
        print(f"❌ Не вдалося надіслати повідомлення: {e}")

# 📤 Функція розсилки по всім чатам для одного клієнта з затримками
async def tag_in_saved_and_send_to_all_chats(client: TelegramClient,
                                             count: int = 2,
                                             delay_between_groups: int = 5,
                                             user_collection_mode: int = 1):
    try:
        await client.start()
        me = await client.get_me()
        print(f"\n🔓 Увійшли як: {me.username or me.id}")

        saved = await client.get_messages('me', limit=1)
        if not saved or not saved[0].text:
            print("❌ В 'Saved Messages' немає підходящих повідомлень.")
            return

        last_msg = saved[0].text

        dialogs = await client.get_dialogs()
        chats = [
            d.entity for d in dialogs if isinstance(d.entity, (Channel, Chat))
        ]

        for chat in chats:
            try:
                await process_chat(client, chat, last_msg, count, user_collection_mode)
                await asyncio.sleep(delay_between_groups)
            except FloodWaitError as e:
                print(
                    f"⏳ Отримано FloodWait: чекаємо {e.seconds} секунд перед наступним чатом..."
                )
                await asyncio.sleep(e.seconds)
            except Exception as e:
                print(
                    f"❌ Помилка при обробці чату {getattr(chat, 'title', 'невідомо')}: {e}"
                )

    finally:
        await client.disconnect()

# Основна функція
async def main():
    print("Виберіть метод авторизації:")
    print("1. 🔐 Вручну (ввести номер, API ID/Hash)")
    print("2. 📂 Через session файли")
    auth_mode = input("Введіть 1 або 2: ").strip()

    print("\n🎯 Виберіть метод збору активних користувачів:")
    print("1. 📊 По статусу онлайну (старий метод)")
    print("2. 💬 По активності в чаті (новий метод - через останні повідомлення)")
    user_mode = int(input("Введіть 1 або 2: ").strip())

    if auth_mode == '1':
        try:
            api_id = int(input("Введіть API ID: ").strip())
            api_hash = input("Введіть API HASH: ").strip()
            phone = input("Введіть номер телефону (у форматі +380...): ").strip()
            session_name = input("Назва для збереження сесії (наприклад, +380...): ").strip()
        except Exception as e:
            print(f"❌ Помилка введення: {e}")
            return

        client = TelegramClient(session_name, api_id, api_hash)
        await client.start(phone=phone)
        print("✅ Авторизація успішна.")

        count = int(input("Скільки користувачів тегнути в кожному чаті? Введи число: "))
        delay_between_groups = int(input("⏱ Затримка між чатами (сек): "))

        await tag_in_saved_and_send_to_all_chats(client, count, delay_between_groups, user_mode)

    elif auth_mode == '2':
        try:
            api_id = int(input("Введіть API ID (один для всіх акаунтів): ").strip())
            api_hash = input("Введіть API HASH: ").strip()
        except Exception as e:
            print(f"❌ Помилка введення: {e}")
            return

        count = int(input("Скільки користувачів тегнути в кожному чаті? Введи число: "))
        delay_between_groups = int(input("⏱ Затримка між чатами (сек): "))
        delay_between_cycles = int(input("♻️ Затримка після повного кола по акаунтах (сек): "))

        session_files = [
            f for f in os.listdir(sessions_folder) if f.endswith('.session')
        ]
        if not session_files:
            print("❌ Не знайдено .session файлів у папці 'sessions'")
            return

        clients = []
        messages = []
        all_chats = []

        for session_file in session_files:
            session_path = os.path.join(sessions_folder, session_file)
            client = TelegramClient(session_path.replace('.session', ''), api_id, api_hash)
            await client.start()
            me = await client.get_me()
            print(f"🔓 Увійшли як: {me.username or me.id}")
            clients.append(client)

            saved = await client.get_messages('me', limit=1)
            if not saved or not saved[0].text:
                print("❌ В 'Saved Messages' цього акаунта немає повідомлення.")
                messages.append(None)
            else:
                messages.append(saved[0].text)

            dialogs = await client.get_dialogs()
            chats = [d.entity for d in dialogs if isinstance(d.entity, (Channel, Chat))]
            all_chats.append(chats)

        max_chats = max(len(chats) for chats in all_chats)

        for chat_index in range(max_chats):
            for i, client in enumerate(clients):
                if chat_index >= len(all_chats[i]) or messages[i] is None:
                    continue

                chat = all_chats[i][chat_index]
                msg_text = messages[i]

                try:
                    await process_chat(client, chat, msg_text, count, user_mode)
                    me = await client.get_me()
                    print(f"📤 Аккаунт [{me.username or me.id}] надіслав повідомлення в чат: {getattr(chat, 'title', 'невідомо')}")
                except FloodWaitError as e:
                    print(f"⏳ FloodWait для акаунта {i + 1} ({e.seconds} сек). Чекаємо...")
                    await asyncio.sleep(e.seconds)
                    try:
                        await process_chat(client, chat, msg_text, count, user_mode)
                        me = await client.get_me()
                        print(f"📤 (Повторно) Аккаунт [{me.username or me.id}] надіслав повідомлення в чат: {getattr(chat, 'title', 'невідомо')}")
                    except Exception as e:
                        print(f"❌ Повторна спроба акаунта {i + 1} не вдалася: {e}")
                except Exception as e:
                    print(f"⚠️ Помилка в акаунта {i + 1}, чат {getattr(chat, 'title', 'невідомо')}: {e}")

                await asyncio.sleep(delay_between_groups)

            await asyncio.sleep(delay_between_cycles)

        for client in clients:
            await client.disconnect()

    else:
        print("❌ Невірний вибір. Введіть 1 або 2.")

if __name__ == "__main__":
    asyncio.run(main())