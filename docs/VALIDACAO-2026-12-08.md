# Architect Store: validação de confiabilidade

Base: `b8ba5fa` (main). Todos os dados, usuários, saldos e integrações do teste
são fictícios. Não houve deploy, chamada ao Telegram, compra, recarga ou Pix real.

## Antes e depois

| Verificação | Antes | Depois nesta branch |
|---|---|---|
| Ambiente Python 3.12 limpo | SQLAlchemy 2.1.10 não instala `greenlet` sem o extra; pytest parava na importação | `sqlalchemy[asyncio]` instala a dependência. 40 testes SQLite passaram, 1 exclusivo de PostgreSQL pulado, 5 subtestes passaram |
| Suíte original com `greenlet` instalado à parte | 32 testes e 5 subtestes passaram; Ruff passou | Ruff passou; PostgreSQL 16.2 local: 41 testes e 5 subtestes passaram |
| Aprovação Pix que chega após estorno | Tentava registrar outro crédito; restrição única impedia o lançamento, mas a conciliação falhava | Retorna estado final sem tocar no ledger; estorno anterior ao primeiro crédito também não movimenta a carteira |
| Conciliação concorrente de fornecedor | Resposta atrasada podia rebaixar o estado do fornecedor, após a própria entrega já estar registrada | Bloqueio de linha na ordem consistente e proteção de estado terminal; teste verifica um débito e uma submissão em concorrência no PostgreSQL |
| Notificação assíncrona do Telegram | Duas mensagens enviadas antes do ACK local; uma interrupção podia repeti-las | Reivindicação atômica antes do envio; uma mensagem, sem código/PIN, com a mesma reivindicação no callback e no reconciliador. Os testes cobrem reinício após envio, worker simultâneo e timeout. Resposta explícita 429 respeita o intervalo antes de permitir reenvio |
| Alembic | Inicialização histórica usa metadados atuais, portanto revisão incremental precisa aceitar colunas criadas no bootstrap | Banco PostgreSQL novo: upgrade até `0003`, downgrade até `0002` e novo upgrade passaram |
| Dependências | Auditor do PyPI sinalizou quatro IDs distintos (sete entradas com duplicatas) em `cryptography==47.0.0` | `cryptography==50.0.2` na resolução testada: nenhum aviso conhecido nos 53 pacotes de terceiros do ambiente auditado |
| Empacotamento | Sem build de imagem neste ambiente | Wheel construído e inspecionado; pacote contém os assets do bot, `store-admin --help` executou e `GET /health/live` respondeu 200 sem rede. Docker Compose 5.8.1 validou a configuração dos perfis padrão e de testes. A imagem Docker não foi construída localmente: daemon indisponível |
| GitHub Actions | [A execução da main](https://github.com/DevKaz-source/architect-store/actions/runs/33028517590) não iniciou devido a bloqueio de cobrança na conta | Workflow agora inclui PostgreSQL 17, migrações e concorrência. O estado atual da conta e o resultado remoto ainda precisam ser verificados. O bloqueio histórico não implica pagamento nem uma falha do código |

Referências: [dependência asyncio do SQLAlchemy](https://docs.sqlalchemy.org/en/21/orm/extensions/asyncio.html),
[Telegram Bot API](https://core.telegram.org/bots/api),
[serviço PostgreSQL no Actions](https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers)
e [advisory de OpenSSL no wheel de cryptography](https://github.com/pyca/cryptography/security/advisories/GHSA-537c-gmf6-5ccf).

## Garantias e limites operacionais

- O alerta não é a entrega. O código permanece criptografado no banco e o usuário
  correto pode recuperá-lo por **Meus pedidos**. Se o processo cair entre a
  reivindicação e o envio, ou se a rede falhar, pode não haver alerta.
  Ao evitar reenvio cego, o sistema não promete entrega exatamente uma vez.
- Um pedido com `notification_claimed_at` preenchido e sem
  `customer_notified_at` é incerto e não deve ser reenviado automaticamente.
  Oriente o usuário a consultar o histórico. No rollback, prefira voltar o código
  preservando a migração aditiva; retirar suas colunas descarta os marcadores.
- O reconciliador não reenvia compra ao fornecedor após erro ambíguo. Sem
  referência confirmada, conserva o estado de revisão. Reembolso parcial Pix
  continua exigindo revisão: o sistema não estima o valor nem modifica o ledger
  automaticamente apenas com o estado de reembolso parcial.
- O vídeo existente pode ser apresentado como demo sandbox. Não apresentar CI
  remoto como aprovado nem habilitar operação comercial até validar imagem
  Docker/PG17 e homologar Mercado Pago, Reloadly e Telegram em testes aprovados.

## Reproduzir sem credenciais reais

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install '.[dev]'
python -m pytest -q
ruff check app migrations scripts tests
docker compose --env-file .env.example --profile test config --no-env-resolution -q
```

Para testar concorrência, use um PostgreSQL local e **descartável**, com um banco
vazio cujo nome termine em `_tests`:

```bash
TEST_DATABASE_URL=postgresql+asyncpg://postgres:senha-de-teste@127.0.0.1:5432/architect_tests python -m pytest -q
```

A suíte cria e remove suas tabelas. Para testar Alembic, use outro banco local
vazio; não aponte a suíte para uma base de aplicação.
