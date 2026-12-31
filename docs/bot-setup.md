# Creating your TeleDrive bot and channel

## 1. Create the bot
1. Open @BotFather in Telegram.
2. Send `/newbot` and follow the prompts for a name and username.
3. Copy the bot token BotFather gives you. Treat it like a password and do not share it.

## 2. Create a private channel
1. Create a new Telegram channel and set it to **private**.
2. Add your bot to the channel as an administrator so TeleDrive can upload and read files.
3. Do not invite other people unless you want them to see the stored files.

## 3. Connect TeleDrive
Open TeleDrive and enter the bot token and channel details in the setup wizard. Upload a small test file first to confirm everything works.

## If the token leaks
Revoke/regenerate it in @BotFather (`/mybots` > your bot > API Token), then update TeleDrive with the new token.
