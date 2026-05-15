# CeuronFinance - Deploy no Render + Supabase

## 1. Enviar código para o GitHub

Crie um repositório com os arquivos:

```
app.py
requirements.txt
assets/index.html
```

## 2. Criar banco no Supabase (PostgreSQL grátis)

1. Acesse https://supabase.com e crie conta
2. Clique **New project**
   - Name: `ceuronfinance`
   - Database Password: anote a senha
   - Region: escolha a mais próxima
   - **Free plan** ✅
3. Após criar, vá em **Project Settings** → **Database**
4. Em **Connection string**, copie a string `postgresql://...` (mode **URI**)
5. Substitua `[YOUR-PASSWORD]` pela senha que você definiu

## 3. Fazer deploy no Render

1. Acesse https://render.com e crie conta
2. **New +** → **Web Service** → conecte seu GitHub
3. Configure:

| Campo | Valor |
|---|---|
| Name | `ceuronfinance` |
| Runtime | `Python 3` |
| Build Command | `pip install --upgrade pip && pip install -r requirements.txt` |
| Start Command | `gunicorn app:app --bind 0.0.0.0:$PORT` |
| Plan | **Free** ✅ |

4. Em **Environment Variables**, adicione:

| Key | Value |
|---|---|
| `DATABASE_URL` | A string `postgresql://...` do Supabase |
| `PYTHON_VERSION` | `3.11.0` |

5. Clique **Create Web Service**

## 4. Adicionar domínio próprio

Em **Settings** → **Custom Domain** → digite seu domínio.
Na Hostinger, crie um **CNAME** apontando para `ceuronfinance.onrender.com`.

## Pronto!

- Login mestre: `lordceuron@gmail.com` / `Novavida@2`
- Dados salvos no **Supabase** (PostgreSQL) — persistentes para sempre
- App acorda sozinho quando alguém acessa (pode levar ~30s no free tier)
