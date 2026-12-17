from .. import loader

# meta developer: @Itachi_Uchiha_sss

@loader.tds
class Stray228pack(loader.Module):
    """Голосовые сообщения от Усатой бубны"""

    strings = {"name": "Stray228pack"}

    async def зальдатенcmd(self, message):
        """| Какие нахуй зальдатен"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/264",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def гутенcmd(self, message):
        """| Гутен фрай таг"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/265",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def эминемcmd(self, message):
        """| Белгородский эменем"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/266",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def зальдатен2cmd(self, message):
        """| Зальдатен"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/267",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def яубийцаcmd(self, message):
        """| Я убийца, я убивал"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/268",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def зихтеcmd(self, message):
        """| Зихте дрихте"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/269",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def двадцатьcmd(self, message):
        """| 20 рублей лёгкие"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/270",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def старомуcmd(self, message):
        """| Всё по старому"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/271",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return

    async def хэндехохcmd(self, message):
        """| Немецкие и маты и не маты"""

        reply = await message.get_reply_message()
        await message.delete()
        await message.client.send_file(
            message.to_id,
            "https://t.me/gachi_mych/272",
            voice_note=True,
            reply_to=reply.id if reply else None,
        )
        return