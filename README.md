# Fluxos de internação no SUS

De onde vêm e para onde vão os pacientes internados pelo SUS. O projeto monta a matriz
origem-destino das internações (município onde o paciente mora → município onde ele foi
internado) a partir das AIHs do SIH/SUS, publicadas pelo DATASUS.

O primeiro estudo de caso é o Entorno do DF: dos moradores dos 12 municípios goianos da Periferia
Metropolitana de Brasília, quantos se internam em Brasília, e quanto isso pesa nos hospitais do DF,
separado por complexidade.

Perguntas que a matriz responde:

- Quanto da internação dos moradores de cada município acontece fora dele, e para onde vai?
- Quais municípios funcionam como polo e quanto da produção deles é de pacientes de fora?
- Como esses fluxos mudam entre atenção básica, média e alta complexidade?

**Estado atual (versão 0.1):** ingestão do FTP do DATASUS, regras de contagem, matriz
origem-destino, autossuficiência, atração, o estudo de caso Entorno → DF e um painel no Power BI.
O Brasil inteiro de 2024 já foi processado (27 UFs, 486 arquivos). Os próximos passos estão no
fim deste arquivo.

![Painel: Entorno → DF](docs/img/painel_entorno.jpg)

## Resultados de 2024

Contagem deste projeto, com as regras descritas mais abaixo (AIH principal, ano pela data de
internação). Os totais conferem com os do TabNet (veja [Conferência com o TabNet](#conferência-com-o-tabnet)).

- **14,0 milhões de internações** pelo SUS no Brasil. 64,0% foram feitas no município onde o
  paciente mora e 1,3% em outra UF.
- **Metade dos municípios quase não interna em casa.** Dos 5.570, 2.857 fazem menos de 20% das
  internações dos próprios moradores; só 378 fazem 80% ou mais.
- **Polos.** Recife é o município que mais recebe pacientes de fora: 221,7 mil internações, 67% do
  que interna. Depois vêm Belo Horizonte (132,7 mil), São Paulo (126,3 mil) e Salvador (101,3 mil).
  O maior fluxo entre dois municípios é Jaboatão dos Guararapes → Recife, com 32,2 mil internações.
- **Entorno do DF.** Os moradores dos 12 municípios do Entorno tiveram 82,6 mil internações; 54,9%
  delas no DF, o que equivale a 18,5% de tudo o que o DF interna. Em Novo Gama, 92% das internações
  são no DF; em Formosa, 13,5%; em Alexânia, 3,4%.

## Dados

| Fonte | O que entra | Como chega |
|---|---|---|
| SIH/SUS, arquivos RD (AIH reduzida) | Uma linha por AIH: município de residência e de internação, datas, complexidade, caráter, especialidade, procedimento, diagnóstico, idade, sexo, óbito, valor e dias de permanência | FTP do DATASUS, `ftp.datasus.gov.br/dissemin/publicos/SIHSUS/200801_/Dados/` |
| IBGE, API de localidades | Nomes e códigos dos municípios | `servicodados.ibge.gov.br`, com cache em `data/ref/` |

Cada arquivo RD é um mês de competência de uma UF de hospital: `RDGO2403.dbc` traz as AIHs
apresentadas em março de 2024 por hospitais de Goiás. O formato `.dbc` é um DBF comprimido: o
[pyreaddbc](https://pypi.org/project/pyreaddbc/) descomprime e o projeto lê do DBF só as colunas
que usa, como texto, do jeito que estão gravadas.

O FTP do DATASUS só aceita conexões vindas do Brasil.

## Regras de contagem

As regras ficam em um único módulo (`src/fluxos_sus/regras.py`) e o relatório de preparação
informa quantas linhas cada uma removeu.

| Regra | Por quê |
|---|---|
| Só AIH principal (`IDENT = 1`) | AIHs de continuação (3) e de longa permanência (5) repetem a mesma internação |
| A mesma AIH em mais de uma competência conta uma vez, a mais recente | AIHs rejeitadas são reapresentadas em meses seguintes |
| O ano é o da data de internação (`DT_INTER`), não o da competência | A competência é o mês de apresentação da conta, não o da internação |
| Para cada ano, também são lidos os 6 primeiros meses de competência do ano seguinte | Uma internação de dezembro pode ser apresentada meses depois; em 2024, ainda havia internações do ano nos arquivos de março de 2025 |
| Município com 6 dígitos; código ignorado (`xx0000`, `000000`, `999999`) fica de fora | Sem origem ou destino não há fluxo; a quantidade removida aparece no relatório |

Se alguma competência ainda não foi publicada no FTP, o ano sai marcado como preliminar.

### Conferência com o TabNet

Os totais de 2024 por UF foram comparados com o TabNet do DATASUS (Morbidade Hospitalar do SUS,
por local de internação: Internações por Ano atendimento segundo Unidade da Federação, período de
processamento jan/2024 a set/2026, consultado em 29/11/2026). O TabNet soma 14.035.424 internações
com data de 2024; este projeto, 14.035.771. A diferença é de 347 internações (0,0025%), e em
nenhuma UF passa de 0,02%. A comparação por UF está em
[`docs/validacao_tabnet_2024.csv`](docs/validacao_tabnet_2024.csv).

## Como usar

### Instalação

Requer Python 3.10 ou mais recente.

```bash
python -m venv .venv
.venv\Scripts\activate             # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
```

### Primeiro teste

```bash
python -m fluxos_sus demo
```

Roda o pipeline inteiro com arquivos RD sintéticos, sem FTP e sem internet, e grava em
`data/demo/` e `outputs/demo/`, separado dos dados reais. Os municípios são reais, as
internações são inventadas.

### Rodar com os dados do DATASUS

1. Confira `config/settings.yaml`: anos de internação, UFs de hospital e o estudo de caso.
2. Rode:

```bash
python -m fluxos_sus verificar      # leitor de .dbc, acesso ao FTP e leitura de um arquivo pequeno
python -m fluxos_sus baixar -v      # arquivos RD → data/raw/sih/ (cache)
python -m fluxos_sus preparar -v    # regras de contagem → data/processed/sih/{ano}/{UF}
python -m fluxos_sus matriz         # tabelas → outputs/ (imprime o estudo de caso)
```

`python -m fluxos_sus executar -v` faz as três últimas etapas de uma vez. Arquivos já baixados
não são baixados de novo (`--refazer` ignora o cache), e quedas de conexão ganham novas
tentativas com espera crescente.

O padrão é DF e GO em 2024, o suficiente para o estudo de caso. Para o Brasil inteiro, coloque as
27 UFs em `ufs` ou passe na linha de comando, sem mexer no arquivo:

```bash
python -m fluxos_sus executar -v --ufs todas --anos 2024
```

A preparação lê um arquivo por vez e a matriz é somada UF por UF, então a memória de um notebook
dá conta.

## Saídas

Ficam em `outputs/`, em Parquet (ou CSV comprimido se o pyarrow não estiver instalado).

| Tabela | Uma linha por | Principais colunas |
|---|---|---|
| `matriz_od` | ano, município de residência, município de internação, complexidade | `internacoes`, `obitos`, `valor_total`, `dias_permanencia`, `uf_res`, `uf_int`, `mesmo_municipio` |
| `autossuficiencia` | ano, município de residência, complexidade | `internacoes_residentes`, `no_proprio_municipio`, `autossuficiencia`, `parcial` |
| `atracao` | ano, município de internação, complexidade | `internacoes_realizadas`, `de_outros_municipios`, `parcela_de_fora` |
| `estudo_caso` | ano, município de origem, complexidade (mais o total do grupo e `todas`) | `parcela_no_destino`, `peso_no_destino`, `no_proprio_municipio`, `outros_municipios` |
| `metadata.json` | rodada | fonte, UFs incluídas e faltantes, anos preliminares e o relatório de cada regra |

O estudo de caso também sai em `estudo_caso.csv`, com ponto e vírgula e vírgula decimal, para
abrir direto no Excel.

As tabelas do painel ficam em `outputs/powerbi/` (veja a seção seguinte).

### Como ler o estudo de caso

- `parcela_no_destino`: dos moradores do município, quantos se internaram em Brasília.
- `peso_no_destino`: das internações feitas em Brasília, quantas foram de moradores daquele
  município.

A primeira mostra a dependência do município em relação ao DF; a segunda, a pressão que ele
coloca sobre a rede do DF.

## Painel no Power BI

O painel fica em `powerbi/painel_fluxos.pbip` (formato PBIP: modelo em TMDL e relatório em PBIR,
legíveis no Git). Ele lê as tabelas de `outputs/powerbi/`, que o `matriz` e o `executar` geram no
final; para refazer só essas tabelas, rode `python -m fluxos_sus exportar-powerbi`.

| Página | O que mostra |
|---|---|
| Entorno → DF | Onde se internam os moradores de cada município do Entorno: no DF, no próprio município ou em outro; e quanto do que o DF interna vem de cada um |
| Fluxos | Para um município ou UF de residência, os destinos dos moradores e os maiores fluxos entre municípios |
| Autossuficiência | Parcela das internações feita no próprio município: quantos municípios ficam em cada faixa, por UF e por município |
| Polos | Municípios que mais internam pacientes de outros municípios |
| Dados e método | Fontes, regras de contagem, limitações e o que cada regra removeu |

| | |
|---|---|
| ![Fluxos](docs/img/painel_fluxos.jpg) | ![Autossuficiência](docs/img/painel_autossuficiencia.jpg) |
| ![Polos](docs/img/painel_polos.jpg) | ![Dados e método](docs/img/painel_dados.jpg) |

Ao abrir pela primeira vez, ajuste o parâmetro `PastaDados` (Transformar dados → Editar
parâmetros) para a pasta `outputs\powerbi\` do projeto no seu computador e atualize.

Modelo: `fato_fluxo` (a matriz) ligada a `dim_residencia` e `dim_internacao` (a mesma tabela de
municípios nos dois papéis) e a `dim_complexidade`. As medidas estão em `powerbi/medidas.dax`.
As coordenadas dos municípios são o centro do território (malha do IBGE), não a sede.

## Limitações

- **Cobertura pelas UFs de hospital.** Com só DF e GO, um morador do Entorno internado em Minas
  Gerais não aparece. A autossuficiência sai marcada como `parcial` até as 27 UFs entrarem.
- **O DF é um município só.** No SIH, Brasília tem um único código (530010), então não dá para
  separar as regiões administrativas.
- **Município de residência declarado.** É o endereço informado na internação. Erros de cadastro
  ou endereço declarado diferente do real subestimam o deslocamento para o DF.
- **Só a rede SUS.** Internações pagas por planos de saúde ou particulares não estão no SIH.
- **Internações, não pessoas.** Quem foi internado três vezes conta três vezes.

## Próximos passos

- Série de 2010 em diante (o Brasil de 2024 já está processado).
- Regiões de saúde: `matriz.agregar_regioes` leva a matriz para qualquer divisão a partir de uma
  tabela município → região.
- Rede de fluxos: grafo dos municípios, detecção de comunidades e comparação das regiões "de fato"
  com as regiões de saúde oficiais.
- Distância percorrida até a internação, por complexidade.
- Mapa de fluxos no painel (as coordenadas já estão em `dim_municipio`).

## Estrutura do repositório

```
config/settings.yaml        período, UFs de hospital, regras de contagem, estudo de caso, FTP
src/fluxos_sus/
  ingest/
    ftp_sih.py              download dos arquivos RD com cache e novas tentativas
    dbc.py                  descompressão e leitura dos .dbc
    municipios.py           nomes e códigos do IBGE
    sintetico.py            arquivos RD sintéticos para o demo e os testes
  regras.py                 regras de contagem
  preparar.py               aplica as regras por UF e ano
  matriz.py                 matriz origem-destino, autossuficiência, atração, regiões
  estudo_caso.py            parcela e peso no destino
  powerbi.py                tabelas do painel (outputs/powerbi) e coordenadas do IBGE
  pipeline.py               etapas chamadas pela linha de comando
powerbi/                    painel do Power BI (PBIP), medidas e tema
docs/                       imagens do painel e conferência dos totais com o TabNet
tests/                      testes (pytest)
```

## Testes

```bash
pytest -q
```

Os testes cobrem cada regra de contagem, o download contra um FTP simulado (quedas, arquivo ainda
não publicado e cache), as contas da matriz e do estudo de caso, o pipeline completo com dados
sintéticos e o painel: cada coluna e medida usada nas páginas existe no modelo e nas tabelas
exportadas, com o tipo certo.

## Dados e créditos

- Internações: Sistema de Informações Hospitalares do SUS (SIH/SUS), Ministério da Saúde,
  disponibilizado pelo [DATASUS](https://datasus.saude.gov.br).
- Códigos e nomes de municípios: [API de localidades do IBGE](https://servicodados.ibge.gov.br/api/docs/localidades).
- Coordenadas: centro da malha municipal da [API de malhas do IBGE](https://servicodados.ibge.gov.br/api/docs/malhas?versao=3).

Os dados são públicos e anonimizados, e continuam sujeitos aos termos das fontes originais.

## Licença

Código sob a licença MIT. Veja [LICENSE](LICENSE).

## Autor

Hevenicio Silva · [hevenicio.dev](https://hevenicio.dev) · [github.com/Hevenicio](https://github.com/Hevenicio)
