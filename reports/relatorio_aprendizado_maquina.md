# MotionLab: classificação de gestos sem contato, do simulador a pessoas reais

João H. R. V. Oliveira, Antônio J. P. Andrade Jr., Marco A. Maciel, Jorge Dias

CESAR School – Recife, PE – Brasil

`{jhrvo,ajpaj,magm,jjsd}@cesar.school`

**Abstract.** MotionLab classifies four hand gestures from ultrasonic readings of an ESP32. On a simulated dataset, a logistic regression baseline did not differ significantly from a compact MLP (test macro F1 0.953 and 0.982). With 18,505 readings from six people, the MLP that fits the board reached 0.841 on an unseen person and beat the baseline (paired difference +0.10, 95% CI 0.03 to 0.17). Trained only on simulated data, models scored 0.63 on real people, against 0.86 with real data: the simulator does not transfer. Recalibrated without the test person, the event stabilizer raised the test episode F1 from 0.36 to 0.73. A still object in the sensing zone fools every model. The pipeline runs MQTT, PostgreSQL, Airflow, MLflow, an API and a dashboard in Docker.

**Resumo.** O MotionLab classifica quatro gestos da mão com leituras de ultrassom de uma ESP32. No dataset simulado, um baseline de regressão logística não se distinguiu de uma MLP compacta (F1-macro de teste 0,953 e 0,982). Com 18.505 leituras de seis pessoas, a MLP que cabe na placa obteve 0,841 em uma pessoa nova e superou o baseline (diferença pareada +0,10, IC 95% de 0,03 a 0,17). Só com o simulado, os modelos renderam 0,63 em pessoas reais, contra 0,86 com dados reais: o simulador não transfere. Recalibrado sem a pessoa de teste, o estabilizador de eventos elevou o F1 por episódio dela de 0,36 para 0,73. Um objeto parado na zona engana todos os modelos. O pipeline usa MQTT, PostgreSQL, Airflow, MLflow, API e dashboard em Docker.

## 1. Introdução

Interfaces por gestos sem contato precisam distinguir aproximação, afastamento, permanência e ausência de ação sem disparar comandos indesejados. O MotionLab usa uma ESP32 com um sensor ultrassônico HC-SR04 e um sensor infravermelho TCRT5000, lidos a cada 70 ms, para reconhecer quatro classes: NEUTRAL (repouso), APPROACH (aproximar), RETREAT (afastar) e HOLD (segurar). As leituras seguem por USB para o dashboard local e por MQTT para o pipeline de dados.

Este relatório descreve a solução de ponta a ponta: a análise exploratória do dataset bootstrap, o tratamento dos dados, o protocolo de validação, a comparação de modelos com teste estatístico e a operação com MQTT, PostgreSQL, Airflow, MLflow, API de inferência, dashboard e Docker. Duas decisões orientam o trabalho. A primeira é separar os dados sempre por participante, porque janelas vizinhas da mesma pessoa são quase idênticas. A segunda é comparar os modelos com um baseline forte, para saber quanto do resultado vem do modelo e quanto vem dos atributos.

O trabalho tem duas etapas. Nas Seções 2 a 5, o protocolo é desenvolvido sobre o dataset bootstrap, gerado pelo simulador do projeto; esses números medem o quanto os modelos aprendem o simulador. Na Seção 6, o mesmo protocolo é aplicado a sessões gravadas com a ESP32 por seis pessoas, e o simulado é comparado diretamente com o real. A distância entre as duas etapas é o principal resultado do relatório.

## 2. Dados e análise exploratória

O dataset bootstrap, versionado no repositório, foi gerado pelo simulador do projeto com semente 42: 4.303 leituras de doze participantes simulados, duas sessões cada, no mesmo período de 70 ms do firmware. Cada sessão alterna trechos de repouso e episódios dos três gestos, com 12 a 16 leituras por episódio (cerca de 1 s). Cada participante tem um deslocamento de distância e uma velocidade próprios, de modo que os grupos não são idênticos.

Antes de qualquer gráfico, dois participantes (sim_p04 e sim_p10) foram reservados para o teste final. A análise exploratória e todas as escolhas de modelagem usam só os dez participantes de desenvolvimento, porque decisões tomadas olhando o teste deixariam a avaliação final otimista.

As leituras são agrupadas em janelas de dez amostras (0,7 s) com passo de duas. De cada janela saem onze atributos, todos calculáveis na ESP32 com aritmética simples: menor, maior, média e desvio da distância filtrada (*d_min*, *d_max*, *d_mean*, *d_std*); variação total (*d_delta*); velocidade média e de pico (*v_mean*, *v_peak*); inclinação da reta ajustada (*trend_slope*); inversões de sentido (*sign_inversions*); fração de detecções do infravermelho (*ir_active_ratio*) e fração de leituras sem eco (*invalid_ratio*). São 1.918 janelas, das quais 1.598 no desenvolvimento. A Tabela 1 resume os atributos nesse conjunto.

**Tabela 1. Estatísticas descritivas dos onze atributos no desenvolvimento**

| Atributo (unidade) | Média | Desvio | Mínimo | Mediana | Máximo |
|:---|---:|---:|---:|---:|---:|
| d_min (cm) | 35,44 | 24,61 | 10,26 | 23,10 | 100,00 |
| d_max (cm) | 73,97 | 21,08 | 13,06 | 77,23 | 100,00 |
| d_mean (cm) | 55,34 | 22,98 | 12,63 | 55,56 | 100,00 |
| d_std (cm) | 14,23 | 10,72 | 0,00 | 13,53 | 39,91 |
| d_delta (cm) | −0,21 | 44,71 | −87,20 | 0,44 | 88,93 |
| v_mean (cm/s) | −0,29 | 70,96 | −138,42 | 0,70 | 142,97 |
| v_peak (cm/s) | 1,90 | 434,41 | −843,40 | 6,11 | 825,83 |
| trend_slope (cm/s) | −0,29 | 74,29 | −182,73 | 0,47 | 176,42 |
| sign_inversions | 0,39 | 0,62 | 0,00 | 0,00 | 3,00 |
| ir_active_ratio | 0,02 | 0,08 | 0,00 | 0,00 | 0,90 |
| invalid_ratio | 0,05 | 0,07 | 0,00 | 0,00 | 0,30 |

As escalas são muito diferentes: o desvio vai de 0,07 a 434. Sem padronização, um modelo baseado em distância entre pontos seria dominado pela velocidade de pico. Essa velocidade chega a 843 cm/s em módulo, valor que não é o de uma mão: é o salto entre um trecho e outro dividido por 70 ms, primeiro sinal de que as transições pesam nos atributos. As distâncias param em 100 cm por causa do limite aplicado no filtro (Seção 3).

A Figura 1 mostra que NEUTRAL concentra 845 das 1.598 janelas (52,9%), e cada gesto tem de 242 a 257. Um classificador que respondesse sempre NEUTRAL acertaria mais da metade das janelas sem reconhecer nenhum gesto. Por isso a métrica principal é o F1-macro, que dá o mesmo peso às quatro classes, acompanhado da taxa de falsos acionamentos em NEUTRAL, o erro mais incômodo para quem usa o sistema.

![Janelas por classe](figuras-am/01_classes.png)

**Figura 1. Janelas por classe nos dez participantes de desenvolvimento**

Na Figura 2, trechos de repouso, com a mão longe (60 a 110 cm), alternam com episódios curtos na zona ativa, abaixo de 50 cm. A passagem de um trecho para o outro é um salto instantâneo de dezenas de centímetros. É uma simplificação do simulador: uma mão de verdade percorre o caminho entre as duas posições. Como os episódios têm de 12 a 16 leituras e a janela tem 10, de 57% a 66% das janelas mantidas, conforme a classe, contêm de uma a quatro leituras do trecho vizinho. Em boa parte, portanto, os modelos aprendem a reconhecer a assinatura desse salto, e não só o movimento do gesto. Esta é a principal ressalva de toda a modelagem.

![Sessão de exemplo](figuras-am/02_trace.png)

**Figura 2. Sessão simulada de exemplo: distância ao longo do tempo, com os trechos de cada gesto, as leituras sem eco e as detecções do infravermelho**

A Figura 3 mostra que o nível da distância separa o repouso dos gestos: a mediana de *d_mean* é 72 cm em NEUTRAL e fica entre 27 e 36 cm nos gestos. A direção distingue os gestos entre si: a mediana de *d_delta* é −26 cm em APPROACH e +6 cm em RETREAT. Nenhum atributo separa as quatro classes sozinho, o que justifica classificar janelas com vários atributos em vez de leituras isoladas.

![Atributos por classe](figuras-am/03_features.png)

**Figura 3. Distribuição de atributos por classe no desenvolvimento**

A Figura 4 mostra que 4,8% das leituras não tiveram eco. A taxa é de 7,1% em NEUTRAL e de 1,3% a 2,6% nos gestos, e entre as sessões vai de 1,7% a 8,8%. Como a taxa depende da classe, a fração de falhas da janela é informativa e entra como atributo, em vez de ser só corrigida. As falhas vêm isoladas ou em pares, nunca três seguidas, o que sustenta a regra de repetir a última leitura válida por até duas leituras.

![Leituras sem eco](figuras-am/04_invalid.png)

**Figura 4. Leituras sem eco por classe e por sessão no desenvolvimento**

A Figura 5 mostra correlação 1,00 entre *v_mean* e *d_delta*, e seis pares acima de 0,90: os quatro atributos de direção formam um único bloco de informação, praticamente independente do bloco de nível da distância. A redundância não prejudica árvores nem modelos regularizados, mas indica espaço para reduzir atributos no firmware. A análise também mostrou que, no dataset simulado, o infravermelho é função exata da distância (ativo em todas as leituras a 13 cm ou menos, e só nelas); no hardware ele responde à refletância da superfície e pode discordar do ultrassom.

![Correlação entre atributos](figuras-am/05_correlations.png)

**Figura 5. Correlação de Pearson entre os onze atributos no desenvolvimento**

## 3. Tratamento dos dados e protocolo de validação

**Valores ausentes.** Leituras sem eco ou fora da faixa física do sensor (2 a 400 cm) são tratadas como ausentes. Não imputamos média nem mediana do dataset: isso usaria informação de outras sessões e não poderia ser repetido na ESP32, que só conhece o passado. Um filtro causal repete a última leitura válida por até duas amostras e, se a falha continuar, assume que não há alvo.

**Limites e ruído.** Leituras acima de 100 cm são limitadas a esse valor (10% das leituras de desenvolvimento), porque além desse ponto a mão está fora da zona de interação. Uma mediana móvel de três leituras remove picos isolados e uma média exponencial (alfa 0,65) suaviza o tremor restante.

**Janelas e rótulos.** Uma janela recebe o rótulo dominante, e só é mantida se ele cobrir pelo menos 60% das leituras; 6,5% das janelas possíveis são descartadas por serem transições ambíguas.

**Codificação e normalização.** O infravermelho booleano entra como fração da janela e as classes são codificadas por índice. Regressão logística, KNN e MLP usam padronização (média zero e desvio um) dentro de um pipeline ajustado só no treino de cada fold; modelos de árvore usam os atributos originais. Modelos que aceitam pesos de classe usam pesos balanceados.

A divisão é sempre por participante. No holdout, 7 participantes ficam para treino, 3 para validação e 2 para teste. A validação cruzada usa StratifiedGroupKFold com cinco folds, que mantém cada participante inteiro em um fold e equilibra a proporção das classes [Roberts et al. 2017]. Também executamos LeaveOneGroupOut, com dez folds, um por participante de desenvolvimento. O Leave-One-Out por janela não se aplica a este problema: janelas consecutivas compartilham 8 das 10 leituras e têm autocorrelação de 0,61 a 0,89 em todos os atributos, de modo que o modelo seria avaliado em cópias quase exatas do que viu no treino. O teste reservado não participa da análise exploratória, da busca de hiperparâmetros nem da escolha do modelo.

**Incerteza do teste.** O F1 do teste vem com um intervalo de confiança de 95% por bootstrap de blocos [Künsch 1989]. As 320 janelas do teste são agrupadas em 52 blocos; cada bloco é um trecho contínuo de mesma classe dentro de uma sessão. Os blocos são reamostrados com reposição 2.000 vezes e o intervalo é dado pelos percentis de 2,5% e 97,5% [Efron e Tibshirani 1993]. Reamostrar blocos, e não janelas isoladas, respeita a dependência entre janelas vizinhas. A diferença de F1 entre dois modelos é calculada nas mesmas reamostragens, o que a torna pareada.

## 4. Modelos e otimização de hiperparâmetros

O baseline é uma regressão logística multinomial sobre os onze atributos padronizados. A escolha tem três motivos: é o modelo aprendido mais simples que usa os mesmos atributos dos demais; mede o quanto do problema é linear, o que dá sentido à comparação com modelos mais complexos; e ocupa cerca de 280 bytes na ESP32, pela estimativa do projeto. Um conjunto de regras fixas de domínio, sem treino, serve de referência adicional. Comparamos cinco famílias: árvore de decisão, Random Forest [Breiman 2001], AdaBoost sobre árvores rasas [Freund e Schapire 1997], KNN [Cover e Hart 1967] e uma MLP compacta, todas em scikit-learn [Pedregosa et al. 2011].

Os hiperparâmetros foram escolhidos por Grid Search em cada família, com a mesma validação cruzada agrupada do desenvolvimento e o F1-macro médio como critério; em empate, vence a menor diferença entre treino e validação. Preferimos a busca em grade à aleatória e ao Optuna porque cada família tem no máximo três hiperparâmetros e 60 combinações: a grade é percorrida por inteiro, o resultado é determinístico e todas as combinações ficam registradas no MLflow para auditoria. No AdaBoost, a profundidade das árvores de base também entra na busca, em vez de ficar fixa em 1. A Tabela 2 lista os valores avaliados, 151 combinações no total, com a configuração escolhida em negrito.

Uma grade só sustenta a escolha se o vencedor não estiver em uma borda que ainda poderia ser ampliada, e nenhum está. Quatro vencedores tocam a borda em limites naturais do hiperparâmetro: uma amostra por folha na árvore e na Random Forest, um vizinho no KNN (caso em que os dois esquemas de peso coincidem) e taxa de aprendizado 1 no AdaBoost, que é o algoritmo original, sem encolhimento. Nos demais, valores além do escolhido foram avaliados e não melhoraram a validação: C = 1000 na regressão logística (0,976 contra 0,977); árvore sem limite de profundidade (empata com a de profundidade 16); Random Forest com 100 árvores ou sem limite de profundidade (0,944 contra 0,946); AdaBoost com 800 estimadores (0,963) ou com árvores de profundidade 4 (0,964), contra 0,966; e MLP de 128×64 (0,984 contra 0,985). O manifesto do experimento registra, para cada família, os vencedores que tocam a borda e o motivo.

**Tabela 2. Grid Search: valores avaliados por modelo (escolhido em negrito), combinações e F1-macro médio do escolhido na validação agrupada**

| Modelo | Valores avaliados | Combinações | F1 |
|:---|:---|:---:|:---:|
| Regressão logística | C: 0,01; 0,1; 1; 10; **100**; 1000 | 6 | 0,977 |
| Árvore de decisão | profundidade: 3; 5; 7; 9; 12; **16**; sem limite · mín. por folha: **1**; 3; 5 | 21 | 0,909 |
| Random Forest | árvores: 25; **50**; 100; 200 · profundidade: 6; 8; 10; **12**; sem limite · mín. por folha: **1**; 2; 4 | 60 | 0,946 |
| KNN | k: **1**; 3; 5; 7; 11; 15 · pesos: **uniforme**; distância | 12 | 0,923 |
| AdaBoost | estimadores: 100; 200; **400**; 800 · taxa: 0,5; **1** · profundidade da base: 1; 2; **3**; 4 | 32 | 0,966 |
| MLP | camadas: 16; 16×8; 32×16; **64×32**; 128×64 · alfa: 0,0001; **0,001**; 0,01; 0,1 | 20 | 0,985 |

O pipeline do Airflow, que roda com uma CPU a cada 15 minutos, usa um perfil compacto da mesma grade, com 49 combinações, para que o treino caiba no intervalo entre execuções. Nesse perfil a grade é curta de propósito, e o manifesto de cada execução aponta os vencedores que ficam em borda. A grade completa é a do experimento de referência deste relatório.

Escolher hiperparâmetros na mesma validação cruzada que mede o desempenho deixa a medida otimista [Cawley e Talbot 2010; Varma e Simon 2006]. Não usamos validação aninhada; por isso o teste reservado, que nunca entrou nas escolhas, é a estimativa final.

## 5. Resultados e análise crítica

A Tabela 3 reúne os resultados no conjunto de desenvolvimento: o F1-macro de treino e de validação nos cinco folds, a diferença entre os dois, o diagnóstico de ajuste e o F1 no LeaveOneGroupOut. O desvio é entre folds, não um intervalo de confiança.

**Tabela 3. F1-macro no desenvolvimento: treino, validação nos cinco folds agrupados, diferença entre os dois, diagnóstico de ajuste e LeaveOneGroupOut**

| Modelo | Treino | Validação<br>(5 folds) | Diferença | Diagnóstico | LOGO<br>(10 folds) |
|:---|:---:|:---:|:---:|:---:|:---:|
| Regressão logística (baseline) | 0,994 | 0,977 ± 0,010 | 0,017 | equilibrado | 0,981 ± 0,010 |
| Regras (referência) | 0,531 | 0,530 ± 0,014 | 0,001 | subajuste | 0,529 ± 0,024 |
| Árvore de decisão | 1,000 | 0,909 ± 0,033 | 0,091 | equilibrado | 0,904 ± 0,042 |
| Random Forest | 0,998 | 0,946 ± 0,031 | 0,052 | equilibrado | 0,941 ± 0,038 |
| KNN | 1,000 | 0,923 ± 0,018 | 0,077 | equilibrado | 0,925 ± 0,026 |
| AdaBoost | 1,000 | 0,966 ± 0,017 | 0,034 | equilibrado | 0,964 ± 0,021 |
| MLP | 1,000 | 0,985 ± 0,013 | 0,015 | equilibrado | 0,982 ± 0,019 |

**Sobreajuste e subajuste.** O diagnóstico da Tabela 3 segue uma regra fixa, aplicada aos folds de desenvolvimento: sobreajuste quando o F1 de treino supera o de validação em mais de 0,10; subajuste quando o F1 de treino fica abaixo de 0,75, isto é, quando o modelo não ajusta nem os dados em que foi treinado; equilibrado nos demais casos. Os dois limiares são convenções do projeto, não testes estatísticos. Pela regra, só as regras fixas estão em subajuste (0,53 no treino e na validação) e nenhum modelo está em sobreajuste (Figura 6). Os que mais se aproximam do limiar são a árvore de decisão, com diferença de 0,091, e o KNN, com 0,077. Na árvore, a validação cresce com a profundidade, de 0,541 com profundidade 3 a 0,909 com 16, e depois estabiliza: a capacidade extra decora o treino, mas não derruba a validação. No KNN com um vizinho, o F1 de treino igual a 1 é esperado, pois cada exemplo é vizinho de si mesmo. Regressão logística e MLP têm as menores diferenças entre os modelos aprendidos (0,017 e 0,015).

![Treino e validação](figuras-am/06_ajuste.png)

**Figura 6. F1-macro de treino e de validação por modelo, com o desvio entre os cinco folds; à direita, o F1 de validação e a diferença entre treino e validação**

O AdaBoost mostra os dois regimes na mesma família. Com árvores de base de profundidade 1, o melhor resultado da grade é 0,660 no treino e 0,629 na validação, e não muda de 100 para 800 estimadores: é subajuste por falta de capacidade da base. Com profundidade 2 a validação sobe para 0,921 e com profundidade 3 chega a 0,966; a profundidade 4 não melhora (0,964). Fixar a base em profundidade 1 teria deixado a família 0,34 abaixo do que ela alcança.

**Estabilidade e generalização.** A Figura 7 mostra o quanto o resultado depende de quem ficou de fora. Regressão logística e MLP são os mais estáveis: no pior participante ficam em 0,96 e 0,94, e o AdaBoost em 0,93. Árvore, Random Forest e KNN espalham mais (desvios de 0,026 a 0,042) e têm participantes abaixo de 0,89. As médias do LeaveOneGroupOut ficam a 0,006 ou menos das médias dos cinco folds em todos os modelos, sinal de que as estimativas não dependem do esquema de validação. No teste reservado, seis dos sete modelos ficam a menos de 1,2 desvio da média da validação. A regressão logística cai mais (0,953 contra 0,977 ± 0,010), mas o intervalo de confiança do seu teste, de 0,903 a 0,988 (Tabela 5), contém a média da validação: com só dois participantes no teste, uma oscilação desse tamanho é esperada.

**Comparação estatística.** Para verificar se as diferenças vão além da variação entre folds, aplicamos o teste de Friedman aos dez folds do LeaveOneGroupOut e, em seguida, o teste de Wilcoxon pareado entre o melhor modelo e cada outro, com correção de Holm [Demšar 2006; Holm 1979]. O Friedman rejeita a igualdade dos modelos (estatística 52,21; p < 0,0001). A Tabela 4 mostra as comparações.

![Estabilidade](figuras-am/07_estabilidade.png)

**Figura 7. F1-macro de cada modelo em cada participante deixado de fora (LeaveOneGroupOut): um ponto por fold e a média**

**Tabela 4. Comparação pareada com a MLP nos dez folds do LeaveOneGroupOut (Wilcoxon com correção de Holm, nível de 5%)**

| Modelo | Posto<br>médio | Diferença média<br>de F1 | p | p<br>corrigido | Diferença<br>significativa |
|:---|:---:|:---:|:---:|:---:|:---:|
| MLP | 1,45 | — | — | — | — |
| Regressão logística (baseline) | 2,15 | 0,002 | 0,578 | 0,578 | não |
| AdaBoost | 2,80 | 0,018 | 0,037 | 0,074 | não |
| Random Forest | 3,90 | 0,042 | 0,002 | 0,012 | sim |
| KNN | 5,10 | 0,057 | 0,002 | 0,012 | sim |
| Árvore de decisão | 5,60 | 0,078 | 0,002 | 0,012 | sim |
| Regras (referência) | 7,00 | 0,454 | 0,002 | 0,012 | sim |

A MLP tem o melhor posto médio, mas **não é significativamente melhor que o baseline**: a diferença média de F1 é de 0,002 e o teste não a distingue do acaso (p = 0,578). O AdaBoost também não se separa da MLP depois da correção de Holm (p corrigido de 0,074), embora o p sem correção, 0,037, aponte uma diferença pequena a favor da rede. Random Forest, KNN, árvore de decisão e regras ficam significativamente abaixo. O valor de 0,002 se repete porque, com dez folds, é o menor p que o teste de Wilcoxon bilateral pode produzir. Os folds compartilham dados de treino, então o teste indica tendência e não independência estrita.

**Teste reservado.** A Tabela 5 e a Figura 8 mostram o desempenho nas 320 janelas dos dois participantes nunca vistos. A MLP obteve F1-macro de 0,982 (IC de 95% de 0,955 a 1,000) e acurácia de 98,8%, sem falsos acionamentos em NEUTRAL. A regressão logística obteve 0,953 (0,903 a 0,988) e 96,9%, também sem falsos acionamentos. Os dois intervalos se sobrepõem, e o da diferença pareada entre os modelos, de −0,005 a 0,073 em torno de 0,029, inclui o zero: o teste tampouco separa a rede do baseline.

**Tabela 5. Teste reservado: F1-macro com intervalo de confiança de 95%, acurácia, falsos acionamentos em NEUTRAL e memória estimada do modelo na ESP32**

| Modelo | F1-macro | IC 95% | Acurácia | Falsos<br>acion. | Memória |
|:---|:---:|:---:|:---:|:---:|---:|
| Regressão logística (baseline) | 0,953 | 0,903–0,988 | 96,9% | 0,0% | 0,3 kB |
| Regras (referência) | 0,546 | 0,479–0,588 | 68,1% | 10,2% | 0,5 kB |
| Árvore de decisão | 0,916 | 0,852–0,960 | 93,8% | 1,8% | 3,5 kB |
| Random Forest | 0,969 | 0,938–0,991 | 97,8% | 0,6% | 184,0 kB |
| KNN | 0,903 | 0,839–0,946 | 92,5% | 2,4% | 50,8 kB |
| AdaBoost | 0,970 | 0,934–0,992 | 97,5% | 2,4% | 141,9 kB |
| MLP | 0,982 | 0,955–1,000 | 98,8% | 0,0% | 12,0 kB |

Nos dois modelos do topo os erros se concentram entre RETREAT e HOLD: a MLP confundiu 3 janelas entre essas classes e a regressão logística, 9. É coerente com o fim de um afastamento lento, em que a distância quase não varia. Quando as janelas são agrupadas em episódios de gesto, a regressão logística reconheceu os 24 episódios do teste sem falsos acionamentos, e a MLP reconheceu 23 com um falso acionamento. As regras confundem principalmente HOLD com APPROACH, o que explica seu F1 baixo.

![Matrizes de confusão](figuras-am/08_matrizes.png)

**Figura 8. Matrizes de confusão no teste, do maior para o menor F1-macro**

**O que o resultado significa.** Nem a validação nem o teste separam a MLP da regressão logística: um modelo linear sobre os onze atributos resolve o problema quase tão bem quanto a rede. Isso mostra que, no dataset simulado, o mérito está nos atributos, e que a tarefa é fácil: os saltos entre trechos (Seção 2) deixam nas janelas uma assinatura que uma combinação linear já captura. O AdaBoost reforça a leitura: com árvores de base de profundidade 3 ele alcança o grupo da frente, mas ocupa 141,9 kB, contra 12,0 kB da MLP e 0,3 kB da regressão logística. Entre modelos que empatam em qualidade, a memória é o que decide. Com dados reais, em que a mão percorre o caminho entre as posições, a vantagem dos atributos deve diminuir; a Seção 6 mostra que é isso que acontece.

**Modelo publicado.** O seletor do modelo embarcado escolhe pela validação, sem consultar o teste, entre as famílias que o exportador para C++ cobre (árvore, Random Forest e MLP), e escolheu a MLP de camadas 64×32. Pela estimativa do projeto, os pesos da rede e as constantes de padronização ocupam 12.008 bytes de flash (os 12,0 kB da Tabela 5), e a inferência usa 608 bytes de pilha. A execução nativa do código C++ exportado reproduziu as classes do Python nas 320 janelas do teste, com diferença máxima de probabilidade de 0,0000005. O firmware do repositório ainda leva a MLP 32×16 do experimento de referência anterior (20261201T043111_071657c0); a MLP 64×32 deste experimento foi exportada e teve a paridade verificada no computador, mas ainda não foi embarcada. Diante do empate estatístico no simulado, a regressão logística, cerca de 43 vezes menor (Tabela 5), seria a candidata natural para a placa. Com dados reais (Seção 6) o empate desaparece, e a MLP passa a superá-la. Latência e memória na própria ESP32 ainda não foram medidas.

## 6. Dados reais: coleta, resultados e comparação com o simulador

**Coleta.** As sessões foram gravadas com a ESP32 pela coleta guiada do dashboard. Cada repetição tem sete etapas: repouso (10 s), aproximar (2 s), repouso, afastar (2 s), repouso, segurar a mão parada a cerca de 15 cm (10 s) e repouso. Antes de cada captura há um tempo de preparo, que não é gravado, e cada captura recebe um número de trecho. O pré-processamento recomeça o filtro em cada trecho, e nenhuma janela atravessa dois trechos. Uma primeira versão do protocolo, com 1,1 s por gesto e sem preparo, foi descartada: a reação da pessoa, de cerca de 0,9 s, jogava cada gesto no trecho seguinte, e os rótulos saíam deslocados.

Seis pessoas, identificadas só por código, gravaram oito sessões, com 18.505 leituras. Quatro trechos em que o rótulo não corresponde ao que o sensor registrou foram excluídos, com o motivo registrado, sem editar os arquivos: dois em que a pessoa trocou o repouso pelo segurar e dois em que a mão saiu do cone no meio do gesto. A p05 foi gravada com um objeto parado a cerca de 31 cm, dentro da zona ativa, e saiu da coorte para ser usada como teste de estresse. Recolocar os quatro trechos não altera o resultado (a MLP vai de 0,818 a 0,819 na média de dez sementes, abaixo): as exclusões não inflam a avaliação. Ficam 15.849 leituras e 7.301 janelas de cinco pessoas. A divisão por participante reservou a p06 para o teste; p01 a p04 formam o desenvolvimento.

**O que muda em relação ao simulador.** A Figura 9 mostra um trecho de cada classe. Aproximar e afastar são rampas contínuas, com leituras falsas isoladas quando a mão sai do cone, e o fundo visto no repouso muda de bancada para bancada (de 58 a 193 cm no desenvolvimento). Os gestos acontecem até 45 cm do sensor, e esse é o limite operacional da instalação: um objeto parado mais perto que isso é lido como mão. O protocolo recomenda o cone livre até 80 cm, para deixar margem; p02 (68 cm), p04 (58 cm) e p06 (79 cm) ficaram abaixo da recomendação, mas com o fundo fora da zona ativa, e foram mantidas. A base é desbalanceada: nas 5.881 janelas de desenvolvimento (p01 a p04), 76% são de repouso, 18% de segurar e aproximar e afastar têm cerca de 2,7% cada. Três diferenças entre as classes aparecem nas medianas dessa população (tabela completa no notebook 03): a distância média separa o repouso (68 cm) do segurar (15 cm) e dos gestos (26 cm no aproximar e 12 cm no afastar); o sinal da velocidade média separa aproximar (−9,5 cm/s) de afastar (+8,3 cm/s); e o segurar é a classe mais concentrada (intervalo interquartil de 1,9 cm na distância média, contra 23 cm no repouso, que depende da bancada). A diferença decisiva está na velocidade. A mediana de *v_peak* fica entre 4 e 28 cm/s nas janelas reais e entre 298 e 516 cm/s nas simuladas, em todas as classes, por causa dos saltos entre trechos do simulador. São os mesmos onze atributos com distribuições que quase não se sobrepõem, um caso de mudança de domínio [Quiñonero-Candela et al. 2009]. A velocidade não é a explicação inteira: retirar *v_peak* do treino simulado leva a MLP de 0,628 a 0,662, mas derruba o Random Forest de 0,661 para 0,576. A diferença está espalhada pelos atributos, e não em um só. O infravermelho disparou em 11 das 18.505 leituras e praticamente não contribui.

![Sessão real](figuras-am-real/09_sessao_real.png)

**Figura 9. Trechos reais de repouso, aproximar, afastar e segurar de uma mesma sessão (p03): distância a cada 70 ms**

**Desenvolvimento e teste.** O protocolo das Seções 3 e 4 foi repetido sem mudanças de método: Grid Search agrupado por participante, LeaveOneGroupOut, teste reservado e reajuste dos modelos com as quatro pessoas de desenvolvimento depois da escolha. Com quatro pessoas, a validação cruzada e o LeaveOneGroupOut coincidem em quatro folds. A busca da MLP só escolhe redes que cabem nos 32 KB de flash da placa: a 128×64 rendeu 0,885 na validação, praticamente o mesmo que a 32×16 escolhida (0,882), e ficou registrada fora da escolha. A grade completa tem 194 combinações, e só o AdaBoost terminou em bordas ampliáveis (100 estimadores, o menor valor, e árvore base de profundidade 6, o maior); como ele ocupa cerca de 190 kB e não cabe na placa, a grade não foi ampliada de novo, e os números dele são um limite inferior. A Tabela 6 reúne os resultados.

**Tabela 6. Dados reais: F1-macro de treino e de validação nos quatro folds do desenvolvimento, diagnóstico de ajuste e teste na p06, com intervalo de confiança, falsos acionamentos e memória**

| Modelo | Treino | Validação<br>(4 folds) | Diagnóstico | Teste<br>(p06) | IC 95% | Falsos<br>acion. | Memória |
|:---|---:|---:|---:|---:|---:|---:|---:|
| Regressão logística (baseline) | 0,867 | 0,803 ± 0,046 | equilibrado | 0,741 | 0,587–0,849 | 9,5% | 0,3 kB |
| Regras (referência) | 0,670 | 0,676 ± 0,082 | subajuste | 0,745 | 0,596–0,839 | 0,0% | 0,5 kB |
| Árvore de decisão | 0,909 | 0,718 ± 0,190 | sobreajuste | 0,752 | 0,577–0,911 | 9,5% | 0,7 kB |
| Random Forest | 0,999 | 0,771 ± 0,153 | sobreajuste | 0,878 | 0,693–0,952 | 3,5% | 92,8 kB |
| KNN | 1,000 | 0,845 ± 0,059 | sobreajuste | 0,842 | 0,666–0,934 | 9,5% | 264,7 kB |
| AdaBoost | 1,000 | 0,763 ± 0,199 | sobreajuste | 0,871 | 0,692–0,962 | 7,9% | 190,6 kB |
| MLP | 0,976 | 0,882 ± 0,059 | equilibrado | 0,841 | 0,653–0,956 | 9,5% | 4,0 kB |

Os dados reais mudam três conclusões do simulado. Primeiro, **aparece sobreajuste**: árvore, Random Forest, KNN e AdaBoost acertam quase todo o treino e caem na pessoa de fora, e a árvore e o AdaBoost ficam abaixo de 0,45 sem a p04. Só a MLP e a regressão logística ficam equilibradas. Segundo, **a MLP supera o baseline linear**: no teste, a diferença pareada é de +0,100, com IC de 0,026 a 0,168 em 26 blocos, que não inclui o zero. Há indício de que, com mão de verdade, uma fronteira linear não basta. Terceiro, **o teste estatístico entre modelos perde poder**: com quatro folds, o Friedman não rejeita a igualdade (p = 0,180), e o menor p possível do Wilcoxon bilateral já é 0,125, de modo que a ordem dos modelos é uma tendência. A MLP de 4,0 kB, a melhor na validação, foi a escolhida para a placa, e o C++ exportado reproduziu as previsões do Python. O resultado dela depende da inicialização e da ordem das janelas: em dez sementes, o F1 na p06 fica em 0,818 ± 0,021 (de 0,794 a 0,857), e o 0,841 da Tabela 6, que vem da semente 42 do experimento, cai dentro dessa faixa. Mesmo o pior caso supera o baseline, que é determinístico (0,741). Random Forest e AdaBoost foram um pouco melhores na p06, com intervalos sobrepostos, mas ocupam 93 e 191 kB. O erro mais comum dos modelos treinados é ler parte do repouso da p06 como segurar; as regras não erram nisso, porque o fundo dela fica longe da zona, mas perdem a maior parte dos aproximar e afastar. Por episódio contínuo, com o estabilizador de eventos calibrado no simulador, o quadro é pior: a MLP reconhece os 12 episódios da p06, mas com 23 disparos duplicados e 19 falsos, e o F1 por episódio fica em 0,36. A recalibração com dados reais está no fim desta seção.

**Simulado × real × misto.** Para medir o valor do simulador, cada pessoa real foi deixada de fora uma vez, e três fontes de treino foram comparadas nela: só o dataset simulado, só as outras pessoas reais e as duas juntas (Tabela 7 e Figura 10). Os hiperparâmetros de cada família são escolhidos dentro de cada rodada e de cada fonte, por Grid Search na grade compacta (49 combinações) com validação agrupada só nos dados de treino daquela rodada; assim, a pessoa de fora não influencia a configuração.

**Tabela 7. F1-macro na pessoa real deixada de fora (média ± desvio em cinco rodadas) por fonte de treino, com hiperparâmetros escolhidos dentro de cada rodada**

| Modelo | Só simulado | Só real | Simulado + real |
|:---|---:|---:|---:|
| Regressão logística (baseline) | 0,626 ± 0,070 | 0,797 ± 0,046 | 0,775 ± 0,039 |
| Regras (referência) | 0,690 ± 0,078 | 0,690 ± 0,078 | 0,690 ± 0,078 |
| Árvore de decisão | 0,623 ± 0,148 | 0,672 ± 0,217 | 0,858 ± 0,049 |
| Random Forest | 0,592 ± 0,069 | 0,787 ± 0,181 | 0,875 ± 0,062 |
| KNN | 0,639 ± 0,077 | 0,848 ± 0,041 | 0,834 ± 0,055 |
| AdaBoost | 0,636 ± 0,060 | 0,767 ± 0,174 | 0,818 ± 0,045 |
| MLP | 0,628 ± 0,094 | 0,863 ± 0,067 | 0,875 ± 0,058 |

![Simulado, real e misto](figuras-am-real/10_simulado_real.png)

**Figura 10. F1-macro agregado nas pessoas reais deixadas de fora, por modelo e fonte de treino, com intervalo de 95% por bootstrap de episódios**

Treinar só com o simulado deixa os modelos aprendidos entre 0,59 e 0,64, abaixo das regras fixas (0,69): é a mudança de domínio descrita acima. Com dados reais, a MLP sobe para 0,863, e o ganho aparece em todas as cinco pessoas. Juntar o simulado ao real quase não muda a MLP (0,875, com intervalos sobrepostos), mas estabiliza os modelos de alta variância: a árvore sobe de 0,672 para 0,858 e o Random Forest de 0,787 para 0,875, porque o volume extra reduz o sobreajuste (sem ele, os dois caem abaixo de 0,45 sem a p04). A regressão logística piora um pouco (de 0,797 para 0,775), puxada pelos dados simulados. O simulador serve para desenvolver o pipeline e, no máximo, como reforço de dados; não substitui a coleta.

**Teste de estresse.** Na p05, com um objeto parado a 31 cm, todos os modelos, nos três regimes de treino, classificaram 100% das janelas de repouso como gesto. O F1-macro do modelo final de cada família ficou entre 0,34 e 0,49; nos três regimes do comparativo, entre 0,20 e 0,50. Para o sensor, um objeto parado na zona é indistinguível de uma mão parada. Mais dados ou outro modelo não resolvem; a solução está na instalação, com nada parado a menos de 45 cm do sensor (o protocolo recomenda o cone livre até 80 cm), e define o escopo de uso do sistema.

**Estabilizador de eventos com dados reais.** O estabilizador original (confiança mínima de 0,6, duas janelas seguidas, 700 ms de espera) rearma a cada 1,4 s enquanto o rótulo se repete, e no segurar de 10 s cada repetição vira um comando duplicado. Ele foi recalibrado sem tocar na p06 nem na p05. Para cada pessoa de desenvolvimento, a MLP do experimento foi treinada nas outras três e previu as janelas dela; nessas previsões fora do treino, uma grade de 288 configurações (confiança mínima, janelas seguidas, tempo de espera, exigência de repouso para rearmar e número de janelas de repouso para destravar) foi avaliada. O critério foi fixado antes: maior F1 por episódio na média das quatro pessoas e, no empate, menos comandos indevidos (falsos e duplicados) por minuto gravado, contando só a duração dos trechos de captura. Venceu confiança mínima de 0,8, duas janelas seguidas, 3 s de espera e rearme só depois do repouso. As configurações seguintes no ranking diferem só no número de janelas de repouso, que não mudou nada; sem a exigência de repouso, o melhor F1 médio cai de 0,93 para 0,80. A configuração foi congelada e aplicada uma única vez ao modelo final na p06 e na p05 (Tabela 8).

**Tabela 8. Estabilizador original → recalibrado, por pessoa: episódios reconhecidos, disparos duplicados e falsos, comandos indevidos por minuto e F1 por episódio (p01 a p04 com previsões fora do treino; p06 e p05 com o modelo final)**

| Pessoa | Reconhecidos | Duplicados | Falsos | Indevidos/min | F1 por episódio |
|:---|---:|---:|---:|---:|---:|
| p01 (fora do treino) | 9/9 → 9/9 | 16 → 0 | 4 → 0 | 7,5 → 0,0 | 0,47 → 1,00 |
| p02 (fora do treino) | 23/23 → 19/23 | 42 → 0 | 6 → 4 | 7,1 → 0,6 | 0,49 → 0,83 |
| p03 (fora do treino) | 9/9 → 9/9 | 14 → 0 | 7 → 2 | 7,8 → 0,7 | 0,46 → 0,90 |
| p04 (fora do treino) | 7/7 → 7/7 | 18 → 0 | 1 → 0 | 7,3 → 0,0 | 0,42 → 1,00 |
| p06 (teste) | 12/12 → 11/12 | 23 → 1 | 19 → 6 | 11,8 → 2,0 | 0,36 → 0,73 |
| p05 (estresse) | 9/9 → 6/9 | 18 → 0 | 86 → 7 | 38,9 → 2,6 | 0,15 → 0,55 |

Na p06, o F1 por episódio sobe de 0,36 para 0,73: os duplicados quase somem (de 23 para 1) e os falsos caem de 19 para 6, ao custo de um episódio perdido. Dos falsos restantes, quatro acontecem com a mão em repouso, coerente com o erro mais comum por janela nela. Na p05, o estabilizador reduz os comandos indevidos de 38,9 para 2,6 por minuto, mas não resolve o objeto na zona: ainda há sete disparos no repouso e três episódios perdidos. A Tabela 8 mede uma pessoa de teste; o ganho precisa ser confirmado em mais pessoas e com gestos espontâneos.

## 7. Arquitetura, MLOps e reprodutibilidade

A Figura 11 resume o caminho dos dados na solução, do dispositivo ao dashboard.

**Aquisição e MQTT.** O firmware da ESP32 publica as leituras por Wi-Fi e MQTT com TLS. Na stack Docker (Figura 11), um dispositivo simulado substitui a placa: publica uma leitura por mensagem, com QoS 1, a cada 70 ms, no mesmo tópico e contrato do firmware, sem parar. Sessões rotuladas para o treino chegam por outro tópico.

![Arquitetura](figuras-am/09_arquitetura.png)

**Figura 11. Caminho dos dados na solução: aquisição, MQTT, armazenamento, pipeline, rastreamento, API e dashboard**

**Recepção e armazenamento.** Um consumidor valida cada mensagem contra o contrato, rejeita duplicatas e só confirma o recebimento ao broker depois de gravar no PostgreSQL. As leituras do dispositivo ficam em uma tabela e as sessões rotuladas em outras duas, com o hash SHA-256 de cada sessão; a leitura posterior confere esse hash. Se o banco ficar fora do ar por instantes, o consumidor espera e o broker guarda as mensagens; no ensaio de falha, nenhuma leitura se perdeu. A Figura 12 mostra a stack em execução: as leituras chegam por MQTT, passam pelo banco e são classificadas ao vivo.

![Dashboard](figuras-am/painel_operacao_relatorio.png)

**Figura 12. Dashboard MotionLab, nível Operação (recorte), durante a execução da stack com o dispositivo simulado: leituras recebidas por MQTT com a classe prevista em cada janela, serviços e indicadores**

**Pipeline no Airflow.** Um DAG com seis tarefas roda na subida da stack e depois a cada 15 minutos: configuração; ingestão, que lê do banco as sessões recebidas, junta com o dataset bootstrap e grava um snapshot imutável identificado pelo hash do conteúdo; preparação, que valida, filtra e gera o arquivo de janelas e atributos; verificação de dados novos, que encerra a execução quando nada mudou desde o último treino; treino, com Grid Search no perfil compacto, validação agrupada e teste; e publicação do modelo validado.

**Rastreamento no MLflow.** Cada execução registra três experimentos [Zaharia et al. 2018]: baselines, comparação dos modelos (parâmetros, métricas, artefatos e modelo salvo) e Grid Search, uma execução por combinação. O modelo escolhido vai para o Model Registry, e a versão que serve a API recebe o alias de produção.

**Integração e API.** A API de inferência carrega o modelo publicado e passa a classificar, sem intervenção, tudo o que chega: cada janela de cada sessão nova e as leituras do dispositivo ao vivo. Para as sessões rotuladas ela compara a previsão com o rótulo e separa o acerto nas sessões que o modelo não usou no treino do acerto nas que usou, que é otimista.

**Dashboard.** O dashboard MotionLab consome a API e tem quatro níveis no painel Motion Intelligence: sinais ao vivo; modelos e experimentos, com métricas, matriz de confusão e as combinações do Grid Search; inferências, com a linha do tempo de cada sessão; e operação (Figura 12), que acompanha em tempo de execução os serviços, as leituras que chegam por MQTT e passam pelo banco, os indicadores e o caminho dos dados até o modelo em produção. Na execução da figura, o modelo publicado acertou 99,6% das 237 janelas de três sessões que não participaram do treino.

**Docker e verificação.** Toda a solução sobe com um único comando, *docker compose up --build*: broker, dispositivo simulado, consumidor, PostgreSQL, Airflow, MLflow, API e dashboard. Um verificador automático percorre 26 conferências de ponta a ponta, entre elas o registro no MLflow, a deduplicação de mensagens, a inferência em dados novos, a gravação no banco e a recuperação depois de derrubar, um por vez, o consumidor, o broker, a API, o MLflow e o banco de dados.

O experimento simulado deste relatório é o 20261201T230248_7b8c0c14, executado a partir do commit b3cacfb do repositório, sem alterações locais, sobre o dataset de hash 38ad556d; as grades de Random Forest e AdaBoost foram ampliadas depois, para a coorte real. O experimento real é o 20261203T185532_747c47b8, do commit 471d66f, sobre a coorte de hash 7a3d39cb. Manifesto, avaliação, notebooks executados e o código que gera as figuras, as tabelas e este documento estão no repositório [Grupo 5 2026].

## 8. Limitações e trabalhos futuros

A coorte real tem cinco pessoas, uma delas no teste, todas do círculo do grupo, na mesma bancada e com o mesmo sensor. Os intervalos de confiança são largos, os testes estatísticos entre modelos têm pouco poder com quatro folds e o intervalo do teste mede a variação entre os episódios de uma pessoa, não entre pessoas. Os gestos foram feitos sob instrução, em tempos fixos; gestos espontâneos podem ser mais difíceis. A p02 gravou duas sessões e responde por quase metade das janelas de desenvolvimento. O desbalanceamento (cerca de três quartos de repouso) não foi compensado no modelo do experimento. Uma análise de sensibilidade, com cada pessoa real de fora e dez sementes, treinou a MLP com pesos por amostra calculados só no treino de cada rodada: com peso balanceado por classe, o F1-macro quase não muda (0,858 para 0,861), mas o recall de aproximar sobe de 0,78 para 0,84 e o de afastar de 0,75 para 0,80, com o falso acionamento no repouso de 2,0% para 2,3%; equilibrar também o peso de cada pessoa dá resultado parecido (0,865). Os pesos são um ajuste candidato para a próxima versão e não mudaram a escolha. O estabilizador recalibrado foi avaliado em uma única pessoa de teste. Janelas sobrepostas reduzem a independência das observações, e a busca de hiperparâmetros não usa validação aninhada. Objetos parados dentro da zona ativa enganam qualquer modelo, como mostrou a p05.

Os próximos passos são ampliar a coorte com pessoas de fora do grupo e bancadas diferentes, gravar gestos em ritmo livre, confirmar o estabilizador recalibrado em mais pessoas, testar os pesos por classe no modelo embarcado, embarcar a MLP escolhida e medir na própria ESP32 a latência e a memória, reduzir os atributos de direção redundantes e usar validação aninhada quando houver pessoas suficientes.

## 9. Conclusão

O MotionLab integra aquisição por sistema embarcado, MQTT, PostgreSQL, Airflow, MLflow, API, dashboard e Docker em um pipeline reprodutível, que retreina e publica o modelo quando chegam dados novos. No simulado, com validação agrupada por participante, Grid Search e teste com intervalo de confiança, a MLP e o baseline linear não se distinguiram. Com seis pessoas reais, o quadro mudou: a MLP que cabe na ESP32 superou o baseline em uma pessoa nunca vista, os modelos de árvore passaram a sobreajustar e treinar só com o simulador rendeu menos que regras fixas, mesmo com os hiperparâmetros escolhidos dentro de cada rodada. O estabilizador de eventos herdado do simulador repetia comandos no segurar; recalibrado só com previsões fora do treino, levou o F1 por episódio na pessoa de teste de 0,36 para 0,73. O resultado principal é que o simulador valida o pipeline, mas não substitui dados reais, e que a instalação do sensor limita o que qualquer modelo consegue.

## Referências

- Breiman, L. (2001). Random forests. *Machine Learning*, 45(1):5–32.
- Cawley, G. C. e Talbot, N. L. C. (2010). On over-fitting in model selection and subsequent selection bias in performance evaluation. *Journal of Machine Learning Research*, 11:2079–2107.
- Cover, T. e Hart, P. (1967). Nearest neighbor pattern classification. *IEEE Transactions on Information Theory*, 13(1):21–27.
- Demšar, J. (2006). Statistical comparisons of classifiers over multiple data sets. *Journal of Machine Learning Research*, 7:1–30.
- Efron, B. e Tibshirani, R. J. (1993). *An Introduction to the Bootstrap*. Chapman & Hall, New York.
- Freund, Y. e Schapire, R. E. (1997). A decision-theoretic generalization of on-line learning and an application to boosting. *Journal of Computer and System Sciences*, 55(1):119–139.
- Grupo 5 (2026). MotionLab: repositório ChickenLittle. https://github.com/jhrvo0/ChickenLittle.
- Holm, S. (1979). A simple sequentially rejective multiple test procedure. *Scandinavian Journal of Statistics*, 6(2):65–70.
- Künsch, H. R. (1989). The jackknife and the bootstrap for general stationary observations. *The Annals of Statistics*, 17(3):1217–1241.
- Pedregosa, F. et al. (2011). Scikit-learn: machine learning in Python. *Journal of Machine Learning Research*, 12:2825–2830.
- Quiñonero-Candela, J., Sugiyama, M., Schwaighofer, A. e Lawrence, N. D. (2009). *Dataset Shift in Machine Learning*. MIT Press, Cambridge.
- Roberts, D. R. et al. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography*, 40(8):913–929.
- Varma, S. e Simon, R. (2006). Bias in error estimation when using cross-validation for model selection. *BMC Bioinformatics*, 7:91.
- Zaharia, M. et al. (2018). Accelerating the machine learning lifecycle with MLflow. *IEEE Data Engineering Bulletin*, 41(4):39–45.
