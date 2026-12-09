# NCAP in the Loop

**NCAP in the Loop** é uma bancada de testes automatizados de sistemas de assistência ao motorista (ADAS) em cenários do **Euro NCAP**. O carro e o cenário rodam no simulador [CARLA](https://carla.org/), e a ECU sob teste conversa com o carro simulado **só por CAN**, como faria num veículo de verdade. A ECU não sabe que está num simulador.

O projeto é um fork do [**Yes, CARLA CAN**](https://github.com/luigiluz/yes-carla-can), de Luigi Luz e colaboradores, aceito no Salão de Ferramentas do SBRC 2026, que liga o CARLA a um barramento CAN virtual. Sobre essa base, acrescentamos a camada `ncap/`, que transforma o simulador numa bancada de testes repetíveis: cenário padronizado, passo de simulação fixo, estado do veículo e radar publicados no CAN, a ECU na malha e o veredito automático (aprovado, reprovado ou inválido), com relatório.

É a parte de simulação do modelo de negócio **HIL-as-a-Service**: o cliente conecta a ECU dele por CAN, a bancada roda a campanha de testes sozinha e devolve um relatório reproduzível.

**Estado: Etapas 0 a 7 validadas** (marcos 1, 2 e 3). Com a ECU de AEB na malha, o CCRs evitou a colisão em **12 de 12** velocidades válidas da matriz do protocolo, e duas execuções independentes da matriz deram resultado **idêntico bit a bit**.

<p align="center">
  <img src="images/ncap-demo-ccrs-sem-ecu.png" alt="CCRs a 50 km/h sem a ECU: o carro de teste bate no alvo parado a 50,5 km/h (REPROVADO)" width="49%">
  <img src="images/ncap-demo-ccrs-ecu.png" alt="CCRs a 50 km/h com a ECU de AEB: o carro para a 9,2 m do alvo (APROVADO), com o painel mostrando o que a ECU vê no CAN" width="49%">
  <br>
  <em>sem a ECU: bate a 50,5 km/h</em> &nbsp;|&nbsp; <em>com a ECU: para a 9,2 m do alvo</em>
</p>

---

## Índice
- [Visão geral da arquitetura](#visão-geral-da-arquitetura)
- [O que já funciona](#o-que-já-funciona)
- [Organização do repositório](#organização-do-repositório)
- [Requisitos](#requisitos)
- [Instalação](#instalação)
- [Scripts do ambiente](#scripts-do-ambiente)
- [Demonstração passo a passo (visual)](#demonstração-passo-a-passo-visual)
- [Experimentos](#experimentos)
- [Mensagens CAN](#mensagens-can)
- [Códigos de saída](#códigos-de-saída)
- [Limites conhecidos](#limites-conhecidos)
- [Testes e validação](#testes-e-validação)
- [Problemas comuns](#problemas-comuns)
- [Próximos passos](#próximos-passos)
- [O que é do fork e o que é nosso](#o-que-é-do-fork-e-o-que-é-nosso)
- [Créditos e licença](#créditos-e-licença)

---

## Visão geral da arquitetura

```mermaid
flowchart LR
    subgraph SIM["Bancada (Ubuntu)"]
        S["Servidor do CARLA<br/>Town04, modo síncrono<br/>passo fixo de 10 ms"]
        R["ncap.run<br/>único cliente que avança a simulação<br/>cenário + piloto + avaliador"]
        P["Ponte CAN<br/>ncap/ponte.py"]
        RD["Radar ARS408 emulado<br/>ncap/radar.py"]
        A["Arbitragem<br/>freio = max(piloto, ECU)"]
        V0[("vcan0<br/>veículo")]
        V2[("vcan2<br/>radar")]
        REL["Relatório<br/>JSON, CSV, HTML"]
    end
    E["ECU de AEB<br/>(equipamento sob teste)<br/>ncap/dut/aeb_ecu.py"]
    S <-->|"tick"| R
    R --> P -->|"0x110–0x150"| V0
    R --> RD -->|"0x60A/0x60B"| V2
    V0 -->|"velocidade"| E
    V2 -->|"objetos"| E
    E -->|"0x0A0 pedido de freio"| V0
    V0 --> A --> R
    R --> REL
```

A cada passo de 10 ms, o `ncap.run`:
1. envia a lista do radar (`vcan2`) e o estado do carro (`vcan0`); o 0x110 fecha o passo;
2. **espera** a resposta da ECU (0x0A0), que ecoa o contador do 0x110 daquele passo;
3. aplica o freio pedido (`freio = max(piloto, ECU)`, acelerador cortado com o AEB ativo);
4. avança a simulação (`tick`) e lê o novo estado.

Como o passo é fixo e a simulação **espera** a ECU a cada passo ("passo travado"), o mesmo teste dá o mesmo resultado, bit a bit, com uma ECU rápida ou lenta. É isso que permite trocar a ECU de software por uma ECU física sem mudar o teste.

Os módulos:
- **Servidor do CARLA** — o simulador, no mapa Town04, com qualidade baixa e sem janela nos testes (com janela só nas demonstrações).
- **`ncap/run.py`** — o único cliente que avança a simulação. Cria o carro de teste (ego), o alvo e o sensor de colisão, roda o piloto automático de velocidade (PI) e o avaliador do protocolo.
- **Ponte CAN** (`ncap/ponte.py`, `ncap/dbc/veiculo.dbc`) — publica o estado do carro no `vcan0`: velocidade, rodas, guinada, acelerações, direção, pedais e carroceria, com contador e convenção ISO 8855.
- **Radar ARS408 emulado** (`ncap/radar.py`, `ncap/dbc/radar.dbc`) — publica no `vcan2` a lista de objetos do radar Continental ARS408 (0x60A/0x60B a cada ~72 ms), a partir da posição real dos atores.
- **ECU de AEB** (`ncap/dut/`) — o equipamento sob teste: um processo separado que só lê o CAN, calcula o tempo até a colisão (TTC) e pede frenagem em estágios.
- **Avaliador** (`ncap/ccrs.py`) — confere as tolerâncias do protocolo Euro NCAP AEB Car-to-Car v4.3.1 e dá o veredito.
- **Matriz e relatório** (`ncap/matriz.py`, `ncap/relatorio_html.py`) — roda todas as velocidades do protocolo, com e sem a ECU, e gera o relatório para o cliente.

---

## O que já funciona

| Etapa | O que entrega | Estado |
|---|---|---|
| 0 | Ambiente do Yes, CARLA CAN funcionando no Ubuntu 26.04 (sudo-rs, conda, logs, desligamento limpo) | ✅ |
| 1 | Simulação em modo síncrono com passo fixo de **10 ms**, medição de desempenho e scripts do ambiente NCAP | ✅ |
| 2 | **Ponte CAN**: o estado do carro publicado no `vcan0` a cada passo | ✅ |
| 3 | **Cenário CCRs** (*Car-to-Car Rear stationary*, alvo parado) com piloto automático e avaliador conforme o protocolo Euro NCAP AEB C2C v4.3.1 | ✅ `marco-1` |
| 4 | **Radar Continental ARS408 emulado** no `vcan2` | ✅ |
| 5 | **ECU de AEB em software**, o equipamento sob teste, validada sem o CARLA (log reproduzido com `canplayer`) | ✅ |
| 6 | **Malha fechada**: a ECU freia o carro pelo CAN, com o freio aplicado no mesmo passo do pedido | ✅ `marco-2` |
| 7 | **Matriz automatizada** (15 velocidades × com/sem ECU) com relatório em CSV e HTML | ✅ `marco-3` |
| — | Validação visual: `--visual` ao vivo, gravação e replay com o painel do CAN | ✅ |
| 8–11 | Mais cenários (CCRm, CCRb, ACC), injeção de falhas, OpenSCENARIO e ECU física | planejadas |

### Resultado da matriz (Etapa 7)

Matriz do CCRs, 100 % de sobreposição, velocidades do §8.2.2.1 do protocolo:

| km/h | Sem a ECU | Com a ECU |
|---|---|---|
| 10 a 65 (12 velocidades) | **reprovado**: bate em velocidade cheia | **aprovado**: para sem contato, de 4,6 a 10,7 m do alvo |
| 70, 75, 80 | inválido: limite da bancada (desvio lateral) | inválido: limite da bancada (para a 5,7, 4,0 e 1,7 m do alvo) |

- **12 de 12 colisões evitadas** com a ECU, nas velocidades válidas.
- O 1º pedido de freio saiu sempre com o TTC entre 1,97 e 2,09 s, e o freio foi aplicado no mesmo passo do pedido.
- **Duas execuções independentes, 30 de 30 casos idênticos bit a bit.**
- De 70 a 80 km/h, o carro de teste deriva mais que os 0,05 m de tolerância lateral, porque anda com o volante fixo. A bancada **se recusa a dar um veredito** nesses casos (veja [Limites conhecidos](#limites-conhecidos)).

<p align="center">
  <img src="images/ncap-matriz-relatorio.png" alt="Relatório HTML da matriz do CCRs: sem a ECU × com a ECU" width="80%">
</p>

---

## Organização do repositório

```
ncap-in-the-loop/
│
├── 0_install_dependencies.sh     # (fork) instala dependências, Miniconda, n4s_env e o CARLA
├── 1_up_environment.sh           # (fork) ambiente completo do Yes, CARLA CAN (teclado, câmera, ataques)
├── 2_down_environment.sh         # (fork) desce o ambiente completo
│
├── ncap/                         # NOSSO: a bancada NCAP
│   ├── up_ncap.sh / down_ncap.sh #   sobe e desce o ambiente NCAP (servidor + vcan0 + vcan2)
│   ├── demo_ccrs.sh              #   demonstração guiada: CCRs sem × com a ECU, ao vivo e em replay
│   ├── demo_matriz.sh            #   demonstração guiada: variação de velocidades e relatório da matriz
│   ├── run.py                    #   ponto de entrada: cenários parado, andando, ccrs e frenagem
│   ├── ccrs.py                   #   cenário CCRs e avaliador (Euro NCAP AEB C2C v4.3.1)
│   ├── piloto.py                 #   piloto PI de velocidade (o "motorista")
│   ├── malha.py, arbitragem.py   #   espera pela ECU e freio = max(piloto, ECU)
│   ├── controle.py               #   controle do ego síncrono (apply_batch_sync)
│   ├── ponte.py                  #   estado do carro -> quadros CAN (veiculo.dbc)
│   ├── radar.py                  #   radar ARS408 emulado -> quadros CAN (radar.dbc)
│   ├── matriz.py                 #   matriz do protocolo e comparação de execuções
│   ├── relatorio_html.py         #   relatório do cliente
│   ├── visual.py, replay.py      #   validação visual: --visual ao vivo, gravação e replay
│   ├── repeticoes.py             #   repete um caso N vezes e confere o resultado bit a bit
│   ├── medir_desempenho.py       #   desempenho do laço (passo de 10 ms)
│   ├── medir_frenagem.py         #   desaceleração do carro do CARLA (tabela do freio)
│   ├── config.py                 #   todas as constantes (protocolo com a §; escolhas nossas com PROPOSTA)
│   ├── dbc/                      #   veiculo.dbc, dut.dbc (versionados); radar.dbc (fora do git)
│   └── dut/                      #   o equipamento sob teste
│       ├── aeb_logica.py         #     decisão da ECU: função pura, sem relógio do sistema
│       ├── aeb_ecu.py            #     o processo da ECU (lê o CAN, responde 0x0A0/0x0A1)
│       ├── reproduzir.py         #     testa a ECU sem o CARLA (canplayer + candump)
│       └── conferir_laco.py, latencia*.py
│
├── validacao/                    # NOSSO: um etapa-N.sh por etapa, com testes negativos
├── tests/
│   ├── fork/                     #   testes originais do Yes, CARLA CAN
│   ├── fork_ajustes/             #   nossos testes do código do fork
│   └── ncap/                     #   testes da bancada NCAP
│
├── CARLA_client_module.py, vehicle_controls_module.py, gui/, can_network/,
│   attacks/, defense/, avtp_network/, sensors/, data/ ...   # (fork) Yes, CARLA CAN
└── images/
```

---

## Requisitos

Você **não precisa** refazer a análise de desempenho para usar o projeto: o passo de 10 ms já vem configurado e foi validado na máquina de referência abaixo, com folga (p99 do laço completo de ~1,3 a 2,5 ms, contra um limite de 7 ms).

| | Recomendado | Máquina de referência (testada) |
|---|---|---|
| Sistema | Ubuntu 22.04 LTS ou mais novo (Debian/Ubuntu) | Ubuntu 26.04 LTS |
| CPU | 8 threads ou mais | AMD Ryzen 7 7735HS (8 núcleos, 16 threads) |
| RAM | 16 GB ou mais | 24 GB |
| GPU | Qualquer uma com Vulkan; integrada serve | AMD Radeon 680M (integrada) |
| Disco | 30 GB livres (o CARLA ocupa ~27 GB) | — |
| Energia | **Notebook na tomada** | — |

**Três cuidados que valem para qualquer máquina:**
- **Reinicie o servidor antes de testes que decidem algo:** `./ncap/down_ncap.sh && ./ncap/up_ncap.sh`. O desempenho do CARLA cai com o tempo de uso, e também logo depois de uma demonstração com janela ou de um replay.
- **Notebook na tomada,** com o perfil de energia em desempenho. Os relatórios registram se a máquina estava na tomada ou na bateria.
- **Feche programas pesados,** como o navegador, durante as medições.

---

## Instalação

```bash
git clone https://github.com/davidbmjr/ncap-in-the-loop.git
cd ncap-in-the-loop
./0_install_dependencies.sh
```

O script instala os pacotes do sistema (`can-utils`, `ffmpeg`, Vulkan etc.), o Miniconda (se faltar; responda **y**), cria o ambiente `n4s_env` com Python 3.9 e baixa o CARLA 0.9.15 (~27 GB) para `carla-0-9-15/`.

Depois, **feche e abra o terminal** e ative o ambiente. Isso vale para todo terminal novo:

```bash
conda activate n4s_env
```

> Use sempre o Python 3.9 do `n4s_env`. O Python do sistema não tem os pacotes do projeto e, no Ubuntu 24.04 e no 26.04, é novo demais para o `carla` 0.9.15, que só existe até o Python 3.10. Os scripts param com uma mensagem clara se o `n4s_env` não estiver ativo.

### Arquivos do radar (fora do git: copie à mão)

O radar emulado e a ECU precisam do DBC do radar, que **não está no repositório** (material da Continental, licença em aberto). Peça os arquivos a quem já os tem e copie-os para `ncap/dbc/`:

| Arquivo | Para quê | Sem ele |
|---|---|---|
| `ncap/dbc/radar.dbc` | radar emulado e ECU | o `ncap.run` com o radar sai com o **código 10**; os testes do radar pulam |
| `ncap/dbc/radar_pdf_0x201.json` | teste do 0x201 contra o PDF | esse teste pula |
| `ncap/dbc/ARS40X_CAN_Database_ID0-7.dbc` | teste que compara o nosso DBC com o original | esse teste pula |

Para conferir: `python -m pytest tests/ -q -rs` não deve mostrar nenhum teste do radar pulado.

---

## Scripts do ambiente

| Passo | Script | O que faz |
|---|---|---|
| 0 | `./0_install_dependencies.sh` | Instala tudo, uma vez só |
| 1 | `./ncap/up_ncap.sh` | Sobe o **ambiente NCAP**: o servidor do CARLA (Town04, sem janela, qualidade baixa) e os barramentos `vcan0` e `vcan2`. Pede a senha do `sudo` |
| 1′ | `UP_NCAP_JANELA=1 ./ncap/up_ncap.sh` | O mesmo, **com janela** (1280×720), só para as demonstrações. As medições recusam este servidor |
| 2 | `./ncap/down_ncap.sh` | Desce tudo: interrompe um `ncap.run` ou uma ECU que estejam rodando, encerra o servidor e apaga os barramentos |
| demo | `./ncap/demo_ccrs.sh` | Demonstração guiada do CCRs (sem × com a ECU, ao vivo e em replay) |
| demo | `./ncap/demo_matriz.sh` | Demonstração guiada da variação de velocidades e do relatório da matriz |

O ambiente NCAP sobe **só** o servidor e os barramentos. Os módulos de teclado e de cliente do Yes, CARLA CAN ficam de fora, porque também comandam o carro e brigariam com o teste. Para usá-los, veja [Ambiente completo do Yes, CARLA CAN](#ambiente-completo-do-yes-carla-can).

> **Nunca deixe os dois ambientes no ar ao mesmo tempo.** O `up_ncap.sh` recusa subir se o ambiente completo estiver rodando, e o `down_ncap.sh` recusa descer no lugar do `2_down_environment.sh`.

---

## Demonstração passo a passo (visual)

São três demonstrações, da mais curta à mais completa. Todas usam o servidor **com janela**: a janela do CARLA mostra o carro de teste, o alvo e um painel com o que a ECU está vendo no CAN.

> O `demo_ccrs.sh` e o `demo_matriz.sh` fazem tudo sozinhos, explicando cada passo e esperando um ENTER entre eles. Abaixo de cada demonstração estão os comandos equivalentes, para rodar à mão.

### Demo 1 — CCRs a 50 km/h: sem a ECU × com a ECU (~1,5 min)

```bash
conda activate n4s_env
./ncap/demo_ccrs.sh                 # ou: ./ncap/demo_ccrs.sh --velocidade 60
```

O script sobe o servidor com janela (pede a senha do `sudo` uma vez, antes do 1º passo, só se precisar trocar o servidor) e roda o mesmo teste duas vezes.

**1. Sem a ECU.** O carro de teste acelera até 50 km/h e segue na direção de um carro parado na mesma faixa.
- A câmera fica atrás do carro de teste.
- Acima dele, um painel amarelo mostra o que a ECU veria no CAN: `ego 50,x km/h | DistLong NN,N m | TTC N,NN s`. A distância e o tempo até a colisão (TTC) caem.
- Sem ninguém para frear, o carro bate em velocidade cheia. No fim, aparece **`REPROVADO`** em vermelho.

**2. Com a ECU de AEB.** O mesmo teste, com a ECU na malha.
- O painel ganha o pedido da ECU, lido do 0x0A0: `AEB —` (sem pedido), `AEB estágio 1, …` (alerta, com o TTC abaixo de 2,6 s), `AEB estágio 2, 4,0 m/s2, FREIO` (abaixo de 2,0 s) e `AEB estágio 3, 9,8 m/s2, FREIO` (abaixo de 1,4 s).
- O carro para antes do alvo, a ~9 m. No fim, aparece **`APROVADO`** em verde.

**3. O replay em câmera lenta.** A execução com a ECU, reproduzida a meia velocidade a partir de 1 s antes do T0 (o instante em que o teste começa a valer pelo protocolo, com o TTC em 4 s). O painel é refeito a partir da gravação, e a marca `T0` aparece acima dele (a marca `IMPACTO` só aparece quando há contato, como no replay da execução sem a ECU).

No terminal, cada execução termina com o veredito e o código de saída: `rc=7` (reprovado) sem a ECU e `rc=0` (aprovado) com ela. De 70 a 80 km/h, as duas saem com `rc=8` (inválido: limite da bancada, veja a Demo 2), e o script explica isso em vez de tratar como erro. No fim, ele mostra uma tabela curta com o veredito, a velocidade de impacto ou a distância de parada e o 1º pedido de freio.

<details>
<summary>Comandos equivalentes, à mão</summary>

```bash
./ncap/down_ncap.sh; UP_NCAP_JANELA=1 ./ncap/up_ncap.sh
python -m ncap.run --cenario ccrs --velocidade 50 --visual --gravar demo-sem-ecu-50          # rc=7 (reprovado)
python -m ncap.run --cenario ccrs --velocidade 50 --ecu software --visual --gravar demo-com-ecu-50   # rc=0 (aprovado)
python -m ncap.replay demo-com-ecu-50 --fator 0.5 --a-partir t0
./ncap/down_ncap.sh
```
As gravações e os relatórios (`demo-...-50.json`) vão para `validacao/evidencias/gravacoes/` (fora do git, ~1 MB cada).
</details>

> O `--visual` e a gravação **não mudam o resultado do teste**, com e sem a ECU: a série inteira do CCRs é idêntica com e sem eles (no CCRs 50 com a ECU, a mesma assinatura bit a bit, `874b761ef7ac48d8`, com e sem `--visual`). A renderização só deixa cada passo mais lento no relógio (~14 ms em vez de ~1 ms), e por isso as medições de desempenho nunca usam o servidor com janela.

### Demo 2 — a variação de velocidades na tela (~1,5 min)

```bash
./ncap/demo_matriz.sh --visual                    # padrão: 20, 50 e 75 km/h
./ncap/demo_matriz.sh --visual 10 40 65 80        # outras velocidades da matriz
```

Para cada velocidade, o script roda o CCRs **com a ECU**, na janela, e no fim mostra uma tabela com o resultado e a situação de cada caso (esperado, limite da bancada ou falha, com a mesma classificação da matriz). Os relatórios ficam em `validacao/evidencias/demos/<data>/`. O caso sem a ECU já apareceu na Demo 1 e está na matriz completa (Demo 3); aqui ele só repetiria a batida. O que se vê:
- **20 km/h:** a ECU para o carro com folga;
- **50 km/h:** o caso de referência (o da Demo 1);
- **75 km/h:** o carro também para antes do alvo, mas o teste sai **inválido (limite da bancada)**: o carro de teste deriva lateralmente mais que os 0,05 m de tolerância do protocolo, e a bancada não dá veredito. É de propósito: mostra que a bancada confere a validade de cada ensaio.

<details>
<summary>Comandos equivalentes, à mão (uma velocidade)</summary>

```bash
UP_NCAP_JANELA=1 ./ncap/up_ncap.sh
python -m ncap.run --cenario ccrs --velocidade 75 --ecu software --visual
```
</details>

### Demo 3 — a matriz completa e o relatório do cliente (~2 min, ou ~4 min com `--comparar`; sem janela)

```bash
./ncap/demo_matriz.sh                 # roda a matriz e abre o relatório
./ncap/demo_matriz.sh --comparar      # roda duas vezes e confere que são idênticas bit a bit
```

A matriz roda **sem janela** (o script troca o servidor se precisar) e grava em `validacao/evidencias/demos/<data>/matriz-a` (e `matriz-b`, com `--comparar`): 15 velocidades do protocolo (10 a 80 km/h, de 5 em 5) × {sem a ECU, com a ECU} = 30 casos, cada um num processo novo. Com velocidades na linha de comando (`./ncap/demo_matriz.sh 20 50 75`), a matriz roda só nelas. No fim, o script abre o `matriz.html` (com `xdg-open`, se houver tela; senão, mostra o caminho):
- os cartões de resumo ("12 de 12 colisões evitadas com a ECU");
- a tabela sem a ECU × com a ECU, com o veredito colorido, a velocidade de impacto ou a distância de parada, o 1º pedido de freio e as tolerâncias;
- o gráfico da velocidade de impacto, com os casos fora da validade hachurados;
- os limites da bancada, escritos para quem lê o relatório;
- com `--comparar`, a linha "2 execuções independentes, resultado idêntico bit a bit (30 de 30 casos)".

<details>
<summary>Comandos equivalentes, à mão</summary>

```bash
./ncap/down_ncap.sh; ./ncap/up_ncap.sh
python -m ncap.matriz --saida validacao/evidencias/matriz-a
python -m ncap.matriz --saida validacao/evidencias/matriz-b
python -m ncap.matriz --comparar validacao/evidencias/matriz-a validacao/evidencias/matriz-b --anotar
xdg-open validacao/evidencias/matriz-a/matriz.html
```
O relatório é autocontido (sem JavaScript nem recursos externos): abre offline e imprime bem.
</details>

> **Depois de qualquer demonstração com janela,** volte ao servidor sem janela antes de medir ou validar: `./ncap/down_ncap.sh && ./ncap/up_ncap.sh`.

---

## Experimentos

Cada experimento usa o ambiente NCAP **sem janela** (`./ncap/up_ncap.sh`), salvo quando indicado.

### Experimento #1 — CCRs sem ECU e repetibilidade

```bash
python -m ncap.run --cenario ccrs --velocidade 50 --json /tmp/ccrs.json; echo rc=$?
python -m ncap.repeticoes --velocidade 50 --n 5
```
- **Esperado:** `REPROVADO`, impacto a ~50,5 km/h no passo 1283 e `rc=7`. Sem ECU, o CCRs reprova sempre: isso prova que o avaliador funciona antes de existir algo para avaliar.
- As 5 repetições, cada uma num processo novo, dão **o mesmo resultado bit a bit** (50,4897519399514 km/h, passo 1283).
- O JSON traz o protocolo, as tolerâncias (cada uma com a seção de origem), o impacto, as séries e o estado do servidor e da máquina.

### Experimento #2 — o carro e o radar no CAN

Num 2º terminal, com um CCRs rodando:

```bash
candump vcan0,110:7FF                    # velocidade do carro, a cada 10 ms
candump -ta vcan2 | head -20             # radar: 201, 700, 60A, 60B, depois 60A/60B a cada ~72 ms
```

### Experimento #3 — a ECU de AEB sem o CARLA

A ECU é testada sozinha, reproduzindo um log CAN com o `canplayer` (sem o servidor do CARLA, só com o `vcan0` e o `vcan2`):

```bash
python -m ncap.dut.reproduzir --sintetico 80 --saida logs/ecu-80
```
- **Esperado:** o 1º pedido de freio no instante previsto pelo TTC real (dentro da tolerância que vem da resolução do radar: ±3 passos a 80 km/h), um 0x0A0 para cada 0x110, nenhuma lista do radar fora de ordem e `RESULTADO: tudo certo`.
- A lógica da decisão (`ncap/dut/aeb_logica.py`) é uma função pura, sem relógio do sistema: o "relógio" da ECU é a contagem dos quadros 0x110. Ela é testada em tabela (TTC → decisão) e numa malha fechada cinemática de 10 a 80 km/h.

### Experimento #4 — malha fechada: a ECU freia o carro

```bash
python -m ncap.run --cenario ccrs --velocidade 50 --ecu software --json /tmp/ccrs-ecu.json; echo rc=$?
python -m ncap.repeticoes --velocidade 50 --n 5 --ecu software
```
- **Esperado:** `APROVADO`, parado a ~9,2 m do alvo, com o 1º pedido de freio no passo 1083 e o freio aplicado no mesmo passo (`atraso 0`), `rc=0`.
- As 5 repetições com a ECU também são **idênticas bit a bit**.
- `--ecu externa` espera uma ECU que já esteja no barramento: é o caminho de uma ECU física.

### Experimento #5 — a matriz do protocolo

```bash
python -m ncap.matriz --saida validacao/evidencias/matriz-a
NCAP_MATRIZ_CARLA=1 python -m pytest -m carla tests/ncap/test_ncap_matriz_carla.py -k ccrs   # a mesma matriz, como pytest
```
Veja a [Demo 3](#demo-3--a-matriz-completa-e-o-relatório-do-cliente-2-min-ou-4-min-com---comparar-sem-janela) para o relatório e a comparação.

### Experimento #6 — desempenho e frenagem (opcional)

```bash
python -m ncap.medir_desempenho                  # o laço cabe no passo de 10 ms? (~3 min)
python -m ncap.medir_desempenho --ecu software   # o mesmo, com a ECU na malha
python -m ncap.medir_frenagem                    # desaceleração do carro do CARLA por posição do pedal
```
- O critério do laço (p99 < 7 ms, laços acima do passo ≤ 0,1 %, máximo < 2 passos) é conferido em cada execução, e o relatório separa o tempo do `tick`, do radar, da ponte e da espera pela ECU.
- A bancada é de **tempo real brando** (Linux + Python): os números são estatísticos. Nos vereditos, isso não importa, porque o passo travado faz o resultado não depender do relógio.

---

## Mensagens CAN

**`vcan0` (veículo)** — `ncap/dbc/veiculo.dbc`. Todas com contador de 0 a 14 (perfil P01 do AUTOSAR E2E) e convenção ISO 8855 (x para a frente, y para a esquerda).

| ID | Mensagem | Ciclo | Conteúdo |
|---|---|---|---|
| 0x110 | VehicleSpeed | 10 ms | velocidade longitudinal (km/h); o contador identifica o passo |
| 0x111 | WheelSpeeds | 10 ms | velocidade das 4 rodas |
| 0x120 | YawRate | 10 ms | taxa de guinada (°/s, positiva para a esquerda) |
| 0x121 | Accel | 10 ms | aceleração longitudinal e lateral |
| 0x130 | Steering | 10 ms | ângulo das rodas |
| 0x140 | Pedals | 10 ms | acelerador, freio e freio de mão |
| 0x150 | BodyStatus | 100 ms | marcha, ré e luzes |

**`vcan0` (saídas da ECU)** — `ncap/dbc/dut.dbc`.

| ID | Mensagem | Ciclo | Conteúdo |
|---|---|---|---|
| 0x0A0 | AEB_Request | 1 por 0x110 | eco do contador do 0x110, pedido de freio, estágio (0–4), desaceleração pedida |
| 0x0A1 | AEB_Status | 100 ms | estado da ECU, alvo, TTC, distância, flags de diagnóstico |

**`vcan2` (radar ARS408 emulado)** — `ncap/dbc/radar.dbc` (fora do git). Subconjunto do radar real, com os mesmos nomes, bits e escalas do DBC original da Continental.

| ID | Mensagem | Ciclo |
|---|---|---|
| 0x201 | RadarState | 1 s |
| 0x700 | VersionID | 1 s |
| 0x60A | Obj_0_Status (cabeçalho da lista) | ~72 ms (70 ou 80 ms) |
| 0x60B | Obj_1_General (um por objeto: DistLong, DistLat, VrelLong...) | junto com o 0x60A |

O radar fica num barramento separado por dois motivos: no carro real ele costuma ter um CAN privado, e os IDs de objetos do ARS408 (0x60A–0x60E) colidem com IDs do Yes, CARLA CAN.

---

## Códigos de saída

| Código | Significado | O que fazer |
|---|---|---|
| 0 | OK (no CCRs: **aprovado**) | — |
| 7 | CCRs **reprovado** (houve contato com o alvo) | Esperado sem a ECU |
| 8 | CCRs **inválido** (tolerância do protocolo violada, T0 não alcançado, mais de uma ECU no barramento etc.) | Veja os motivos no relatório |
| 1 | Erro: o `ncap.run` não conseguiu rodar; a matriz teve algum caso com falha; o `--comparar` achou diferença; o replay não achou a gravação ou deixou sobras | Veja a mensagem e o relatório |
| 2 | `--bus valuecan` ainda não implementado | — |
| 3 | O servidor já estava em modo síncrono | Outro cliente está rodando ou uma sessão travou: `./ncap/down_ncap.sh && ./ncap/up_ncap.sh` |
| 4 | Barramento CAN indisponível | `./ncap/up_ncap.sh`; não rode junto com outro teste |
| 5 / 6 | Sem reta suficiente / colisão inesperada no cenário de medição | Veja o relatório |
| 9 | Servidor em outro mapa | Suba pelo `up_ncap.sh`, que já abre no Town04 |
| 10 | `ncap/dbc/radar.dbc` não encontrado | Copie o arquivo à mão, ou rode com `--sem-radar` |
| 11 | Medição recusada: servidor com janela | `./ncap/down_ncap.sh && ./ncap/up_ncap.sh` |
| 12 | Replay recusado: a gravação é de outro mapa | — |
| 13 | ECU sem resposta (timeout de 30 ms) | Confira se a ECU está no ar |
| 14 | A ECU em software não ficou pronta | Veja o log da ECU |
| 15 | Outra ECU já respondendo no `vcan0` | `./ncap/down_ncap.sh` encerra ECUs soltas |
| 16 | O controle do carro não foi aplicado pelo servidor | Reinicie o servidor |
| 130 | Interrompido (Ctrl+C), depois da limpeza | — |

Com `--json arquivo.json`, o relatório completo vai para um arquivo.

O `ncap.dut.reproduzir` (Experimento #3) tem códigos próprios: 0 tudo certo, 1 reprovado, 3 `vcan` ausente, 4 `vcan` ocupado (tráfego de outro teste), 5 ECU não pronta e 10 sem o `radar.dbc`.

---

## Limites conhecidos

A bancada não substitui o ensaio em pista nem um laboratório credenciado: os resultados seguem o procedimento do protocolo, mas não são oficiais. Os limites medidos, que também aparecem no relatório do cliente:

- **Sem controle lateral.** O carro de teste anda com o volante fixo. De 70 a 80 km/h, ele deriva 0,15 a 0,17 m, além da tolerância de 0,05 m, e esses casos saem como "limite da bancada", nunca como aprovados.
- **Freio forte demais abaixo de ~20 km/h.** Nessa faixa, o carro do CARLA freia a 20–26 m/s², o que é fisicamente impossível. Cada parada é conferida contra um carro real a 8 m/s², e todas as da matriz resistem (a 10 e 15 km/h, a parada inteira fica nessa faixa; a conferência foi feita à mão e o relatório ainda deixa a coluna vazia).
- **Piso do acelerador zero.** Com o acelerador em zero, o carro do CARLA já desacelera ~4,7 m/s². O estágio parcial da ECU (4 m/s²) sai mais forte do que pede, o que deixa o resultado otimista. Mesmo assim, a malha fechada cinemática com os valores pedidos (sem os exageros do CARLA) para o carro sem contato de 10 a 80 km/h.
- **Tempo real brando.** Linux + Python não garantem o pior caso. Nos vereditos, o passo travado torna o resultado independente do relógio. A garantia rígida de prazo fica para a ECU física.
- **Radar sem ruído.** O radar emulado usa a posição real dos atores, sem ruído, sem objetos fantasmas e sem falhas (a injeção de falhas é da Etapa 9).

---

## Testes e validação

```bash
python -m pytest tests/                   # todos os testes sem o CARLA (segundos)
python -m pytest tests/fork/              # só os originais do Yes, CARLA CAN
python -m pytest tests/fork_ajustes/      # só os nossos testes do código do fork
python -m pytest tests/ncap/              # só os testes da bancada
python -m pytest -m carla tests/          # testes com o servidor do CARLA no ar
python -m pytest -m vcan tests/           # testes que precisam só do vcan0/vcan2
bash validacao/etapa-7.sh                 # validação completa de uma etapa
bash validacao/demos.sh                   # as demonstrações (sandbox + as 3 demos com o CARLA)
```

Use sempre `python -m pytest`, e não `pytest`: os testes importam os módulos da raiz do repositório, e só o `python -m` coloca a raiz no `sys.path`.

Cada etapa tem um script `validacao/etapa-N.sh`. Ele roda as verificações automáticas e os **testes negativos**: a mesma verificação é repetida contra uma cópia do código com um defeito plantado (um "mutante") e **tem que falhar**, e só nos testes esperados. Assim, um teste que passaria com o código errado é descoberto. Cada etapa também roda as validações das anteriores (regressão). Os scripts de ambiente são testados num ambiente isolado, com `sudo`, `ip` e `pgrep` falsos: nada de verdade sobe ou é derrubado.

---

## Problemas comuns

| Sintoma | Causa e solução |
|---|---|
| `conda: command not found` | `source ~/miniconda3/etc/profile.d/conda.sh && conda init bash`, depois feche e abra o terminal |
| `ERRO: o ambiente conda 'n4s_env' não está ativo` | `conda activate n4s_env` |
| Código 3 (servidor síncrono) | Uma execução anterior travou: `./ncap/down_ncap.sh && ./ncap/up_ncap.sh` |
| Código 10 (sem o `radar.dbc`) | Copie os arquivos do radar à mão (veja [Instalação](#instalação)) |
| Relatório com p99 alto ou passos acima de 10 ms | Servidor no ar há muito tempo, depois de uma demonstração com janela, ou notebook na bateria: reinicie o servidor e ligue o carregador |
| A janela do CARLA abre, mas fica vazia | É o esperado: os carros só aparecem enquanto um teste roda |
| O relatório HTML não abre no Firefox | O Firefox em snap não lê o `/tmp`: copie o arquivo para a sua pasta pessoal, ou use outro navegador |
| `RTNETLINK answers: File exists` | Sobrou algo de outra sessão: rode o `down` do ambiente que estava no ar |
| `modprobe vcan` falha | `sudo apt install linux-modules-extra-$(uname -r)` |
| `candump ... \|` com `timeout` não mostra nada | O `candump` guarda a saída no buffer; use `candump -n 2000 vcan0 \| awk '{print $2}' \| sort -u` |
| Comando longo quebra ao colar | Cole numa linha só, sem `\` |

---

## Ambiente completo do Yes, CARLA CAN

Para dirigir o carro pelo teclado, ver o tráfego CAN na tela ou rodar os experimentos de ataque e defesa do projeto original:

```bash
./1_up_environment.sh --map Town04     # aperte Enter na pausa
./2_down_environment.sh
```

Teclas na janela do CARLA: **F1/F2/F3** mudam o tamanho dos painéis (informações, tráfego CAN, câmera), **F4** troca o campo de visão, **TAB** troca a posição da câmera, **M** pausa a câmera AVTP, **G** liga o radar do CARLA e **H** mostra a ajuda. O tamanho das janelas segue `CARLA_WIN_SCALE` e `CONTROLS_WIN_SCALE` (fração do monitor principal).

Os experimentos de ataque, IDS e a câmera pela rede AVTP estão documentados no [README original do Yes, CARLA CAN](https://github.com/luigiluz/yes-carla-can#readme).

---

## Próximos passos

| Etapa | O quê |
|---|---|
| — | **Controle lateral** do carro de teste, para a matriz ficar válida também de 70 a 80 km/h |
| 8 | Mais cenários: CCRm (alvo andando mais devagar), CCRb (alvo freando) e ACC (a ECU controlando também o acelerador) |
| 9 | Injeção de falhas: silenciar um ID, congelar o contador, corromper o CRC, atrasar mensagens, objeto fantasma no radar, radar com falha |
| 10 | Cenários em OpenSCENARIO, o formato padrão da indústria |
| 11 | **ECU física**: a ECU de AEB num microcontrolador, ligada à bancada por uma interface CAN (ValueCAN 4-2), com os vereditos comparados com os da ECU em software |

---

## O que é do fork e o que é nosso

Este repositório é um fork do [Yes, CARLA CAN](https://github.com/luigiluz/yes-carla-can). O código do fork continua onde o upstream o deixou, para que as atualizações (`git fetch upstream && git merge upstream/main`) continuem entrando sem conflito de pastas.

| Pasta ou arquivo | Origem | Conteúdo |
|---|---|---|
| `ncap/` | **nosso** | toda a bancada NCAP |
| `validacao/` | **nosso** | um `etapa-N.sh` por etapa, com testes negativos; as evidências (`validacao/evidencias/`) ficam fora do git |
| `tests/fork/` | fork | os testes originais do Yes, CARLA CAN |
| `tests/fork_ajustes/` | **nosso** | nossos testes das correções e melhorias no código do fork |
| `tests/ncap/` | **nosso** | testes da bancada |
| `tests/conftest.py` | fork, **alterado** | o stub do `carla` e os marcadores `carla` e `vcan` |
| `gui/layout.py` | **nosso** | cálculos das janelas e painéis |
| o resto | fork | módulos do Yes, CARLA CAN, alguns alterados (abaixo) |

### Arquivos do fork que alteramos

| Arquivo | Etapa ou branch | Motivo |
|---|---|---|
| `0_install_dependencies.sh` | Etapa 0 | instala o `ffmpeg` (o receiver da câmera precisa do `ffplay`) |
| `1_up_environment.sh` | Etapa 0, visualização | para com erro se o conda não estiver ativo; `SUDO_ENV` no lugar de `sudo -E` (o sudo-rs do Ubuntu 26.04 ignora o `-E`); saída dos módulos e do servidor em `logs/`; captura AVTP só com `AVTP_CAPTURE=1`; limpa o `veth-s` que sobrava; confere se os módulos continuam de pé |
| `2_down_environment.sh` | Etapa 0 | `sudo kill` só no processo python de cada módulo; espera o cliente do CARLA; apaga o `veth-s`; fecha o `ffplay` órfão |
| `CARLA_client_module.py` | Etapa 0, `feat/ocultar-paineis`, visualização | handler de SIGTERM idempotente; teclas F1/F2/F3; janela do tamanho do monitor principal |
| `vehicle_controls_module.py` | Etapa 0, visualização | fecha o barramento CAN no `finally`; SIGTERM idempotente; janela do tamanho do monitor principal |
| `avtp_network/receiver.py` | Etapa 0 | trata o SIGTERM e fecha o `ffplay` |
| `gui/keyboard_control.py` | Etapa 0, `feat/ocultar-paineis`, visualização | não abre mais um barramento CAN que nunca usava; teclas F1–F4 |
| `gui/hud.py`, `gui/can_traffic_display.py`, `sensors/camera.py` | visualização | painéis em 100/75/50%/oculto |
| `gui/camera_manager.py`, `gui/world.py` | visualização | F4 troca o campo de visão; TAB com uma câmera de perseguição mais afastada |
| `tests/conftest.py` | Etapas 1 e 5 | marcadores `carla` e `vcan` |
| `.gitignore` | várias | ignora `logs/`, `validacao/evidencias/`, `.carla_home/`, `docs_locais/`, os `.md` de trabalho (exceto este README) e os arquivos do radar |

A documentação de trabalho (`CLAUDE.md`, `ROADMAP.md` e os `validacao/*.md`, com as decisões e os números de cada etapa) fica fora do git por enquanto: só o README é versionado.

---

## Créditos e licença

- Base: [**Yes, CARLA CAN**](https://github.com/luigiluz/yes-carla-can), de Luigi Luz e colaboradores (SBRC 2026, Salão de Ferramentas), sob licença MIT. Ao usar este trabalho, cite também o artigo original.
- Cenários: *Euro NCAP TEST PROTOCOL – AEB Car-to-Car systems*, versão 4.3.1 (fevereiro de 2024). O protocolo é citado só como referência; o projeto não é afiliado à Euro NCAP, e os resultados não são oficiais.
- Radar: *Standard Radar Interface – Technical Documentation*, Continental (ARS408). O DBC original e o nosso `radar.dbc` **não** estão no repositório.
- Licença: MIT (veja [LICENSE](LICENSE)).
