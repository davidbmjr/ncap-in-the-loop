# NCAP in the Loop

Testes automatizados de sistemas de assistência ao motorista (ADAS) em cenários do **Euro NCAP**, rodando no simulador **CARLA**, com a ECU sob teste conversando com o carro simulado **por CAN**, como faria num veículo de verdade.

O projeto é um fork do [**Yes, CARLA CAN**](https://github.com/luigiluz/yes-carla-can), de Luigi Luz e colaboradores, aceito no Salão de Ferramentas do SBRC 2026, que liga o CARLA a um barramento CAN virtual. Sobre essa base, acrescentamos a camada `ncap/`, que transforma o simulador numa bancada de testes repetíveis: cenário padronizado, passo de simulação fixo, estado do veículo publicado no CAN e veredito automático (aprovado, reprovado ou inválido).

É a parte de simulação do modelo de negócio **HIL-as-a-Service**: os mesmos cenários rodam hoje contra uma ECU em software e, no futuro, contra uma ECU física ligada por uma interface CAN.

---

## O que já funciona (Etapas 0 a 4 validadas)

| Etapa | O que entrega | Estado |
|---|---|---|
| 0 | Ambiente do Yes, CARLA CAN funcionando no Ubuntu 26.04 (sudo-rs, conda, logs, desligamento limpo) | ✅ |
| 1 | Simulação em modo síncrono com passo fixo de **10 ms**, medição de desempenho e scripts do ambiente NCAP | ✅ |
| 2 | **Ponte CAN**: o estado do carro (velocidade, rodas, guinada, acelerações, direção, pedais, carroceria) publicado no `vcan0` a cada passo | ✅ |
| 3 | **Cenário CCRs** (*Car-to-Car Rear stationary*, alvo parado) com piloto automático de velocidade e avaliador conforme o protocolo Euro NCAP AEB C2C v4.3.1 | ✅ |
| 4 | **Radar Continental ARS408 emulado** no `vcan2`: lista de objetos (0x60A/0x60B) a cada 72 ms e estado do sensor (0x201/0x700), a partir da posição real dos atores | ✅ |
| 5 | ECU de AEB em software (o equipamento sob teste) | próxima |
| 6 | Malha fechada: a ECU freia o carro pelo CAN | próxima |
| 7 | Matriz de testes automatizada com relatório | próxima |
| 8–11 | Mais cenários (CCRm, CCRb, ACC), injeção de falhas, OpenSCENARIO e ECU física | planejadas |

**Hoje, sem ECU, o CCRs reprova sempre, e do mesmo jeito.** Isso é proposital: prova que o avaliador funciona antes de existir algo para avaliar. A partir da Etapa 6, o mesmo teste deve passar a aprovar com a ECU de AEB na malha.

---

## Como funciona

```mermaid
flowchart LR
    subgraph PC["Computador (Ubuntu)"]
        S["Servidor do CARLA<br/>Town04, sem janela<br/>modo síncrono, passo 10 ms"]
        R["ncap.run<br/>único cliente que avança a simulação<br/>cenário + piloto + avaliador"]
        P["Ponte CAN<br/>ncap/ponte.py"]
        RD["Radar ARS408 emulado<br/>ncap/radar.py"]
        V0[("vcan0<br/>barramento do veículo")]
        V2[("vcan2<br/>barramento do radar")]
        E["ECU de AEB<br/>(Etapa 5)"]
    end
    S <-->|"tick"| R
    R --> P --> V0
    R --> RD --> V2
    V0 --> E
    V2 --> E
    E -.->|"pedido de freio 0x0A0<br/>(Etapa 6)"| V0
```

A cada passo de 10 ms, o `ncap.run` envia os quadros CAN do passo anterior, avança a simulação (`tick`), lê o estado do carro e codifica os próximos quadros. Como o passo é fixo e só o `ncap.run` avança a simulação, o mesmo teste dá o mesmo resultado a cada execução.

O radar fica num barramento separado (`vcan2`) por dois motivos: no carro real ele costuma ter um CAN privado, e os IDs de objetos do ARS408 (0x60A–0x60E) colidem com IDs do Yes, CARLA CAN.

---

## Requisitos e configuração recomendada

Você **não precisa** refazer a análise de desempenho para usar o projeto. O passo de 10 ms já vem configurado e foi validado na máquina de referência abaixo, com muita folga: o p99 ficou em ~1,3 ms só para o `tick` e em ~1,9 ms para o laço completo (com a ponte CAN), contra um limite de 7 ms, e nenhum passo estourou os 10 ms.

| | Recomendado | Máquina de referência (testada) |
|---|---|---|
| Sistema | Ubuntu 22.04 LTS ou mais novo (Debian/Ubuntu) | Ubuntu 26.04 LTS |
| CPU | 8 threads ou mais | AMD Ryzen 7 7735HS (8 núcleos, 16 threads) |
| RAM | 16 GB ou mais | 24 GB |
| GPU | Qualquer uma com Vulkan; integrada serve | AMD Radeon 680M (integrada) |
| Disco | 30 GB livres (o CARLA ocupa ~27 GB) | — |
| Energia | **Notebook na tomada** | — |

Os autores do Yes, CARLA CAN testaram a base num Intel i5-1135G7 com Iris Xe (integrada) no Debian 13 e no Ubuntu 22.04.

Cada execução do `ncap.run` já mostra no relatório o p99 do passo e quantos passos estouraram o tempo. Se numa máquina mais fraca o p99 passar de 7 ms, veja a seção [Checagem de desempenho](#checagem-de-desempenho-opcional).

**Três cuidados que valem para qualquer máquina:**
- **Reinicie o servidor antes de testes que decidem algo:** `./ncap/down_ncap.sh && ./ncap/up_ncap.sh`. O desempenho do CARLA cai com o tempo de uso: com 57 minutos no ar, o p99 do laço subiu de ~1,9 ms para ~8 ms; com o servidor recém-iniciado, voltou a ~1,4 ms, e o resultado do teste foi idêntico. Os relatórios mostram há quanto tempo o servidor está no ar.
- **Notebook na tomada,** com o perfil de energia em desempenho. Na bateria, o p99 chegou a ~5 ms.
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

---

## Primeiros passos

### 1. Subir o ambiente NCAP

```bash
conda activate n4s_env
./ncap/up_ncap.sh
```

O script pede a senha do `sudo` (para criar os barramentos virtuais) e sobe:
- o **servidor do CARLA** já no mapa Town04, sem janela, em qualidade baixa, com o log em `logs/carla_server.log`;
- o **`vcan0`** (veículo) e o **`vcan2`** (radar).

Leva menos de um minuto. No fim, ele mostra o próximo comando.

### 2. Conferir que tudo funciona

```bash
python -m ncap.run --cenario parado --passos 500
```

Cria o carro, roda 5 s de simulação e mostra o tempo de cada passo. Termina com código 0.

### 3. Ver o carro no CAN

Num segundo terminal, com uma execução rodando:

```bash
candump vcan0
```

| ID | Mensagem | Ciclo | Conteúdo |
|---|---|---|---|
| 0x110 | VehicleSpeed | 10 ms | velocidade longitudinal (km/h) |
| 0x111 | WheelSpeeds | 10 ms | velocidade das 4 rodas |
| 0x120 | YawRate | 10 ms | taxa de guinada (°/s, positiva para a esquerda) |
| 0x121 | Accel | 10 ms | aceleração longitudinal e lateral |
| 0x130 | Steering | 10 ms | ângulo das rodas |
| 0x140 | Pedals | 10 ms | acelerador, freio e freio de mão |
| 0x150 | BodyStatus | 100 ms | marcha, ré e luzes |

Todas trazem um contador de 0 a 14, como no perfil P01 do AUTOSAR E2E. O layout completo está em [`ncap/dbc/veiculo.dbc`](ncap/dbc/veiculo.dbc). Os sinais seguem a convenção ISO 8855 (x para a frente, y para a esquerda), e não a do CARLA.

### 4. Rodar o teste CCRs

```bash
python -m ncap.run --cenario ccrs --velocidade 50
```

O carro acelera até 50 km/h com um piloto automático de velocidade, mantém a velocidade e segue na direção de um carro parado na mesma faixa. O avaliador confere as tolerâncias do protocolo a partir do T0 (tempo até a colisão de 4 s) e dá o veredito.

**Resultado esperado hoje: `reprovado`** (código de saída 7), com batida em velocidade cheia, porque ainda não há ECU de AEB.

Velocidades válidas: de 10 a 80 km/h (§8.2.2.1 do protocolo).

### 5. Conferir a repetibilidade

```bash
python -m ncap.repeticoes --velocidade 50 --n 5
```

Roda o CCRs 5 vezes, cada uma num processo novo, e confere se o veredito, a velocidade de impacto e o passo do impacto se repetem. O resultado vai para `validacao/evidencias/etapa-3/`.

### 6. Descer o ambiente

```bash
./ncap/down_ncap.sh
```

Interrompe o `ncap.run`, se estiver rodando (a limpeza dele devolve o servidor ao estado original), encerra o servidor e apaga os barramentos.

---

## Códigos de saída do `ncap.run`

| Código | Significado | O que fazer |
|---|---|---|
| 0 | OK (no CCRs: **aprovado**) | — |
| 7 | CCRs **reprovado** (houve contato com o alvo) | Esperado enquanto não houver ECU |
| 8 | CCRs **inválido** (tolerância do protocolo violada, T0 não alcançado etc.) | Veja os motivos no relatório |
| 3 | O servidor já estava em modo síncrono | Outro cliente está rodando ou uma sessão travou: `./ncap/down_ncap.sh` e `./ncap/up_ncap.sh` |
| 4 | Barramento CAN indisponível | `vcan0`/`vcan2` não existem: rode `./ncap/up_ncap.sh` |
| 9 | Servidor em outro mapa | Suba pelo `up_ncap.sh`, que já abre no Town04 (trocar de mapa com o servidor no ar derruba o CARLA 0.9.15) |
| 10 | `ncap/dbc/radar.dbc` não encontrado | O DBC do radar fica fora do git: copie o arquivo à mão para `ncap/dbc/radar.dbc`, ou rode com `--sem-radar` |
| 5 / 6 | Sem reta suficiente / colisão inesperada no cenário de medição | Veja o relatório |
| 130 | Interrompido (Ctrl+C), depois da limpeza | — |

Com `--json arquivo.json`, o relatório completo vai para um arquivo: estatísticas do passo, estado da máquina (tomada ou bateria, perfil de energia), velocidades e veredito.

---

## Checagem de desempenho (opcional)

Só é necessária numa máquina bem diferente da de referência, ou se o relatório de uma execução mostrar o p99 acima de 7 ms.

```bash
python -m ncap.medir_desempenho
```

Leva cerca de 2 minutos: 4 medições (carro parado e andando, com e sem relógio real). Deixe o notebook **na tomada** e feche programas pesados. A regra aplicada é:
- **p99 abaixo de 7 ms:** passo de 10 ms (o padrão);
- **p99 abaixo de 14 ms:** use passo de 20 ms, passando `--passo 0.02` ao `ncap.run`;
- **acima disso:** a máquina não sustenta o teste em tempo real.

A folga de cerca de 30% fica reservada para a ponte CAN e para a ECU das próximas etapas.

---

## Ambiente completo do Yes, CARLA CAN (com janela)

Para dirigir o carro pelo teclado, ver o tráfego CAN na tela ou rodar os experimentos de ataque e defesa do projeto original, use o ambiente completo:

```bash
./1_up_environment.sh --map Town04     # aperte Enter na pausa
./2_down_environment.sh
```

Os testes NCAP rodam **sem renderização** de propósito: com a renderização ligada, o `tick` passa de ~1,3 ms para ~20 ms no p99, o dobro do passo de 10 ms.

> **Nunca deixe os dois ambientes no ar ao mesmo tempo.** O `up_ncap.sh` recusa subir se o ambiente completo estiver rodando, e o `down_ncap.sh` recusa descer no lugar do `2_down_environment.sh`.

Teclas na janela do CARLA:

| Tecla | Função |
|---|---|
| F1 / F2 / F3 | Painel de informações / tráfego CAN / miniatura da câmera: 100% → 75% → 50% → oculto |
| F4 | Campo de visão da câmera: 90° → 110° → 130° |
| TAB | Troca a posição da câmera (inclui uma de perseguição mais afastada) |
| M | Pausa a transmissão da câmera pela rede AVTP |
| G | Liga e desliga o radar do CARLA |
| H | Ajuda com todas as teclas |

Tamanho das janelas: `CARLA_WIN_SCALE` (padrão 0.85) e `CONTROLS_WIN_SCALE` (padrão 0.35), relativos ao monitor principal. Com mais de um monitor, `CARLA_WIN_DISPLAY` e `CONTROLS_WIN_DISPLAY` escolhem onde cada janela abre. Exemplo: `CARLA_WIN_SCALE=0.6 ./1_up_environment.sh --map Town04`.

O vídeo da câmera pela rede AVTP (receiver) e os experimentos de ataque e IDS estão documentados no [README original do Yes, CARLA CAN](https://github.com/luigiluz/yes-carla-can#readme).

---

## Testes e validação

```bash
python -m pytest tests/              # testes sem o CARLA (segundos)
python -m pytest -m carla tests/     # testes com o servidor do CARLA no ar
bash validacao/etapa-3.sh            # validação completa de uma etapa
```

Cada etapa tem um script `validacao/etapa-N.sh`. Ele roda as verificações automáticas e os **testes negativos**: a mesma verificação é repetida contra uma versão com defeito plantado ou contra o código anterior à etapa, e **tem que falhar**. Assim, um teste que passaria com o código errado é descoberto. Os scripts de ambiente (`up_ncap.sh`, `1_up` etc.) são testados num ambiente isolado, com `sudo`, `ip` e `pgrep` falsos: nada de verdade sobe ou é derrubado durante a validação.

---

## Problemas comuns

| Sintoma | Causa e solução |
|---|---|
| `conda: command not found` | `source ~/miniconda3/etc/profile.d/conda.sh && conda init bash`, depois feche e abra o terminal |
| `ERRO: o ambiente conda 'n4s_env' não está ativo` | `conda activate n4s_env` |
| Código 3 (servidor síncrono) | Uma execução anterior travou: `./ncap/down_ncap.sh && ./ncap/up_ncap.sh` |
| Relatório com p99 alto ou passos acima de 10 ms | Servidor no ar há muito tempo ou notebook na bateria: reinicie o servidor e ligue o carregador |
| `RTNETLINK answers: File exists` | Sobrou algo de outra sessão: rode o `down` do ambiente que estava no ar |
| `modprobe vcan` falha | `sudo apt install linux-modules-extra-$(uname -r)` |
| `candump vcan0 \| ...` com `timeout` não mostra nada | O `candump` guarda a saída no buffer; use `candump -n 2000 vcan0 \| awk '{print $2}' \| sort -u` |
| Comando longo quebra ao colar | Cole numa linha só, sem `\` |

---

## Estrutura do `ncap/`

```
ncap/
├── up_ncap.sh / down_ncap.sh   # sobe e desce o ambiente NCAP (servidor + vcan0 + vcan2)
├── run.py                      # ponto de entrada: cenários parado, andando e ccrs
├── ccrs.py                     # cenário CCRs: posiciona o alvo e avalia (Euro NCAP AEB C2C v4.3.1)
├── piloto.py                   # piloto PI de velocidade com anti-windup
├── ponte.py                    # estado do carro -> quadros CAN (veiculo.dbc)
├── radar.py                    # radar ARS408 emulado -> quadros CAN no vcan2 (radar.dbc)
├── periodos_radar.py           # confere períodos, ordem e MeasCounter do radar num candump
├── dbc/veiculo.dbc             # mensagens 0x110–0x150
├── dbc/radar.dbc               # subconjunto do ARS408 (FORA do git: copie à mão)
├── repeticoes.py               # repete o CCRs N vezes e confere o resultado
├── medir_desempenho.py         # checagem de desempenho (opcional)
├── config.py                   # todas as constantes; as escolhas nossas estão marcadas como PROPOSTA
└── ...                         # estatísticas, relógio de tempo real, estado da máquina etc.
```

Convenção do `config.py`: todo valor que vem do protocolo cita a seção (por exemplo, `§8.4.2`); todo valor que é escolha nossa está marcado como `PROPOSTA`.

---

## Créditos e licença

- Base: [**Yes, CARLA CAN**](https://github.com/luigiluz/yes-carla-can), de Luigi Luz e colaboradores (SBRC 2026, Salão de Ferramentas), sob licença MIT. Ao usar este trabalho, cite também o artigo original.
- Cenários: *Euro NCAP TEST PROTOCOL – AEB Car-to-Car systems*, versão 4.3.1 (fevereiro de 2024).
- O DBC original do radar Continental ARS408 **não** está no repositório: é material da Continental. O emulador do radar (Etapa 4) usa um DBC próprio, só com as mensagens necessárias, que fica fora do git até decidirmos a licença. Sem ele, os testes do radar pulam com aviso e o `ncap.run` sai com o código 10 (ou rode com `--sem-radar`).
- Licença: MIT (veja [LICENSE](LICENSE)).
