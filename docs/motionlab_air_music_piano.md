# Air Music: modo Piano (teclado na mesa)

O Air Music tem dois modos, escolhidos no seletor **Teremim / Piano** do topo do módulo:

| Modo | Entrada | Comportamento |
| --- | --- | --- |
| Teremim | posição contínua 0..1 (`SignalTracker`, EMA) | a nota acompanha a mão o tempo todo, com glide |
| Piano | distância **bruta** de cada frame (`frames[].d`) | teclas fixas de 3 cm; cada tecla toca **uma vez** |

## Como o Piano decide uma nota

A distância a partir do sensor é dividida em teclas de largura fixa (padrão 3 cm) a partir da
distância da 1ª tecla (padrão 5 cm): Dó, Ré, Mi, Fá, Sol, Lá, Si, Dó′… (escala maior natural; a
plica indica a oitava de cima). Com 8 teclas de 3 cm o teclado ocupa de 5 a 29 cm.

A máquina de estados (`PianoTracker` em `terminal/web/static/music.js`) recebe uma leitura por frame:

1. **Ataque:** a nota toca quando a mão fica em uma tecla por *N* leituras seguidas
   (**Confirmação**, padrão 2). Um pico isolado de uma leitura não dispara nada.
2. **Mão parada não re-dispara.** Trocar de tecla gera uma nova nota.
3. **Soltura:** sem leitura válida ou com a mão fora do teclado por *M* leituras (**Soltar após**,
   padrão 2), a nota é solta. Uma leitura perdida isolada não interrompe a nota.
4. **Histerese:** enquanto uma tecla está ativa, a faixa dela fica alargada em ±0,6 cm (ajustável,
   no máximo 1/3 da tecla). Ruído na borda entre duas teclas não faz a nota alternar.
5. **Repetir a mesma nota** (Dó, Dó, Sol, Sol…): tire a mão do feixe e volte. Com os padrões e
   período de 70 ms, isso leva cerca de 4 leituras (~280 ms); com 50 ms, ~200 ms.

O Piano usa a distância bruta porque o EMA do servidor (alfa 0,45) leva cerca de 4 leituras para
chegar a 90% de um degrau: a nota atrasaria e passaria por teclas intermediárias. A confirmação
por N leituras e a histerese fazem o papel do filtro, com atraso previsível de N−1 períodos. No
modo Piano a interface busca `/api/live` a cada ~30 ms (em vez de 70 ms) e processa todos os
frames novos, em ordem, sem pular nenhum.

O guia **Brilha, brilha, estrelinha** mostra a sequência de notas, sublinha a próxima e marca a
tecla esperada com um ponto laranja; ele avança só quando a tecla certa é tocada.
A música usa Dó, Ré, Mi, Fá, Sol e Lá (cabe nas 8 teclas padrão).

## Piano no Motion Canvas

No **Motion Canvas**, o botão **Piano** (barra inferior) liga o mesmo teclado da mesa ali dentro:
mesmo instrumento, mesma calibração e mesmo som do Air Music (ligar o botão já põe o Air Music no
modo Piano e ativa o áudio). Cada ataque solta ondas e um brilho na posição horizontal da tecla,
com uma cor por nota (Dó vermelho, Ré laranja, Mi amarelo… Si violeta; o Dó′ repete a cor do Dó com
onda mais rápida). As partículas próximas são empurradas e o brilho dura enquanto a nota soa. A
distância continua movendo o campo como antes. O nome da nota aparece no canto superior. Na demo
do navegador, clique e segure na tela: a posição horizontal escolhe a tecla.

## Calibração com o sensor real

1. Deite o HC-SR04 na borda da mesa, apontando ao longo dela, **erguido 3–5 cm** (ou levemente
   inclinado para cima) para que o feixe não reflita no próprio tampo.
2. Conecte a ESP32, abra **Air Music → Piano** e clique em **Ativar áudio**.
3. Ponha a mão (palma voltada para o sensor, dedos juntos) onde quer o **centro do Dó** e clique
   em **Calibrar: mão no centro do Dó**. A 1ª tecla passa a começar meia tecla antes da mão.
   Também dá para ajustar **1ª tecla** e **Largura da tecla** nos controles deslizantes.
4. Para o teclado de papel, imprima [impressao/teclado_piano_a4.pdf](impressao/teclado_piano_a4.pdf)
   em A4 deitada e **tamanho real (100%)**; confira a barra de 10 cm com uma régua. Para outra
   calibração: `python docs/impressao/gerar_teclado_a4.py --inicio 5 --largura 3 --teclas 8`.
   Sem impressora, o painel mostra as **Marcas da régua** (bordas das teclas em cm a partir do sensor). Marque-as
   numa régua ou numa tira de papel na mesa e escreva os nomes das notas entre as marcas.
5. Passe a mão devagar sobre cada tecla e confira no teclado da tela que a tecla destacada bate com
   a marca. Se a leitura "Mão: … cm" oscilar mais de ~1 cm parada, aumente a **Histerese** (até
   1,0 cm) ou a **Confirmação** (3 leituras); se a nota demorar, use Confirmação 1.
6. Opcional: em **Período do sensor**, escolha 60 ou 50 ms para notas mais rápidas. O valor "medido"
   mostra o intervalo real entre frames (média dos últimos 200).

Sem placa, use o botão **Demo**: clique e segure numa tecla (soltar o botão é tirar a mão); o
sinal sintético tem ruído de ±0,4 cm para exercitar a histerese. A demonstração do servidor
(`python -m terminal.web --demo`, porta DEMO) também alimenta o Piano com frames simulados.

## Limites físicos

- **Resolução e ruído:** o eco do HC-SR04 tem resolução de ~0,3 cm, mas com a mão o ruído típico
  é de ±1 cm (cone de ~15°, dedos e palma refletem em distâncias diferentes). Teclas menores que
  ~2,5 cm ficam pouco confiáveis; 3 cm com histerese de 0,6 cm é o equilíbrio padrão.
- **Faixa útil:** abaixo de ~4 cm a leitura é instável; acima de ~35–40 cm o cone já tem
  ~10 cm de raio e pega outros objetos da mesa. Com 8 teclas de 3 cm (5–29 cm) o teclado fica
  dentro da faixa boa; 12 teclas (5–41 cm) já chegam ao limite.
- **Taxa de notas:** uma leitura a cada 70 ms dá ~14 leituras/s; com confirmação 2 e soltura 2,
  o máximo prático é de 3–4 notas/s (repetição exige soltar). Com 50 ms, ~5 notas/s.
- **Temperatura:** a conversão usa 343 m/s (~20 °C). A 28 °C o som é ~1,3% mais rápido, o que
  desloca 24 cm de teclado em ~0,3 cm; a calibração pela 1ª tecla absorve a maior parte.

## Período de amostragem (50–70 ms)

O firmware já aceita, sem regravar, o comando de bancada `PERIOD n` (limitado a 50..500 ms em
`firmware/main/main.cpp`); o painel envia `PERIOD 50|60|70` por `POST /api/lab
{"cmd": "sensor_period", "period_ms": …}`. Abaixo de 50 ms não é aceito: o datasheet do HC-SR04
recomenda ≥60 ms entre disparos para o eco residual de uma medição não cair na seguinte. 50 ms
funciona numa mesa sem paredes próximas; se aparecerem leituras curtas espúrias, volte para 60 ms.
O período volta a 70 ms quando a ESP32 reinicia.

## Revisão do caminho sensor → Air Music (pontos de melhoria)

| # | Onde | Problema | Situação |
| --- | --- | --- | --- |
| 1 | `signals.py` (EMA α=0,45) | ~4 leituras (~280 ms a 70 ms) para 90% de um degrau; no teremim a nota passa por notas intermediárias e cada troca re-ataca nos timbres Vidro/Pluck | Piano usa a distância bruta |
| 2 | `music.js` `pickNote` | arredondamento sem histerese: com ±1 cm de ruído a nota alterna na fronteira (com 2 oitavas pentatônicas são só ~4 cm por nota) | Piano tem histerese; teremim mantém (futuro: histerese também no `pickNote`) |
| 3 | `lab.js` | o instrumento lia só o último `signal` a cada quadro; os frames chegam em rajadas pelo polling de 70 ms e os intermediários eram ignorados | Piano processa todos os frames novos e faz polling a ~30 ms |
| 4 | `signals.py` | `HOLD_LAST_VALID_MS = 300`: depois que a mão sai, a última distância vale por 300 ms e a nota do teremim continua soando | Piano solta após 2 leituras ruins |
| 5 | `signals.py` | velocidade calculada sobre o valor já filtrado: ainda mais atrasada que a posição | sem mudança |
| 6 | `profiles.py` | zona ativa padrão 5–45 cm; acima de ~35 cm o cone pega a mesa e objetos | documentado; Piano tem faixa própria |
| 7 | firmware, período | 70 ms fixo na conexão; o comando `PERIOD` existia mas o host não o usava | painel envia 50/60/70 ms |
| 8 | `sensor_types.h` timeout 25 ms | cobre ~4,3 m, muito além da mesa; aumenta a janela de ecos fantasmas e o tempo bloqueado por leitura | futuro: 6–8 ms (~1–1,3 m) para uso na mesa (exige regravar) |
| 9 | `sensors_driver.cpp` | medição por espera ocupada com `digitalRead`; clones do HC-SR04 que seguram o ECHO alto sem eco fazem a guarda de 2 ms invalidar leituras seguidas | futuro: captura por interrupção/RMT |
