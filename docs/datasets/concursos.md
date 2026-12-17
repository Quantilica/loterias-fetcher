---
dataset:
  id: concursos
  fonte: loterias
  titulo: Concursos das loterias da Caixa
  resumo: Um registro por concurso de cada modalidade, com data, dezenas sorteadas, arrecadação e estimativa de prêmio.
  orgao: Caixa Econômica Federal
  pagina_oficial: https://loterias.caixa.gov.br
  licenca: "Não informada pela fonte: a página inicial do portal de loterias da Caixa não traz licença nem termo de uso dos dados (conferido em 2026-11-09)."
  periodicidade: "um concurso por sorteio; a planilha é refeita a cada atualização do portal (a Caixa não informa a frequência)"
  cobertura: {inicio: 1962-09, fim: em-curso}
  unidade: um concurso de uma modalidade
  granularidade: {espacial: nacional, temporal: dia}
  formato_bruto: XLSX, uma planilha por modalidade, cabeçalho na primeira linha, valores em reais como texto ("R$1.234,56") e datas como texto (dd/mm/aaaa)
  lake: {estado: convertido, particoes: [modalidade], chave: [modalidade, concurso], colunas: 7}
  unidades_de_medida:
    concurso: número do concurso (Loteria Federal e Extração, mesmo número)
    valor_arrecadacao_total: R$
    valor_acumulado: R$
    valor_estimativa_premio: R$
  dados_pessoais: nenhum
  eras: []
  revisado_em: 2026-11-09
  versao_fetcher: 0.2.2
---

# Concursos das loterias da Caixa

## Resumo

Resultado de cada concurso das loterias federais da Caixa: a data do sorteio, as dezenas sorteadas, a arrecadação do concurso e a estimativa de prêmio do concurso seguinte. Serve para estudar a série histórica dos sorteios e da arrecadação de cada modalidade.

## Ficha técnica

<!-- gerado:ficha -->

| Campo | Valor |
|---|---|
| Dataset | `loterias/concursos` |
| Órgão | Caixa Econômica Federal |
| Página oficial | https://loterias.caixa.gov.br |
| Licença | Não informada pela fonte: a página inicial do portal de loterias da Caixa não traz licença nem termo de uso dos dados (conferido em 2026-11-09). |
| Periodicidade | um concurso por sorteio; a planilha é refeita a cada atualização do portal (a Caixa não informa a frequência) |
| Cobertura | 1962-09 a em-curso |
| Unidade (uma linha) | um concurso de uma modalidade |
| Granularidade | espacial: nacional; temporal: dia |
| Formato bruto | XLSX, uma planilha por modalidade, cabeçalho na primeira linha, valores em reais como texto ("R$1.234,56") e datas como texto (dd/mm/aaaa) |
| Estado no lake | convertido |
| Partições | `modalidade` |
| Chave | `modalidade`, `concurso` |
| Colunas | 7 |
| Unidades de medida | `concurso`: número do concurso (Loteria Federal e Extração, mesmo número); `valor_arrecadacao_total`: R$; `valor_acumulado`: R$; `valor_estimativa_premio`: R$ |
| Dados pessoais | nenhum |
| Eras | nenhuma |
| Revisado em | 2026-11-09 |
| Versão do fetcher | 0.2.2 |

## Origem e coleta

- O fetcher baixa a planilha de resultados históricos de cada modalidade pelo endereço `/api/resultados/download?modalidade=<nome>` da API do portal de loterias. O endereço da API é lido de um arquivo de parâmetros do portal; se ele falhar, o fetcher usa o endereço padrão.
- No bruto, o arquivo se chama `concursos/<modalidade>@AAAAMMDD.xlsx`, em que o sufixo é a data da coleta. A planilha traz todos os concursos desde o primeiro; cada versão nova substitui a anterior no lake.
- A Caixa chama a Super Sete de "Super 7" no parâmetro de download (o nome "Super Sete" devolve erro 404).
- Conferido em 2026-11-09 pela listagem do bruto: há versões diárias de 2026-11-02 a 2026-11-09, para as onze modalidades.

## Conteúdo

- Uma linha por concurso. Na Loteria Federal, a linha é uma extração (o número fica na coluna `Extração` da planilha, e o lake o grava em `concurso`).
- Cobertura real, conferida na planilha de 2026-11-07: Mega-Sena 1 a 3082 (1996-03-11 a 2026-11-06), Quina 1 a 7161 (1994-03-13 a 2026-11-06), Lotofácil 1 a 3823 (2003-09-29 a 2026-11-06), Dupla Sena 1 a 3029, Dia de Sorte 1 a 1341 (2018-05-19 em diante), Timemania 1 a 2464 (2008-03-01 em diante), Super Sete 1 a 919 (2020-10-02 em diante), +Milionária 1 a 405 (2022-05-28 em diante), Loteca 1 a 1280 (2002-02-18 em diante), Loteria Federal 6097 extrações entre 1 e 6115 (1962-09-15 a 2026-11-04) e Lotomania 1 a 2996 (1999-10-02 a 2026-11-06). O lake tem uma linha por concurso em todas as modalidades: 1341, 3029, 6097, 1280, 3823, 2996, 405, 3082, 7161, 919 e 2464 linhas, na ordem Dia de Sorte, Dupla Sena, Loteria Federal, Loteca, Lotofácil, Lotomania, +Milionária, Mega-Sena, Quina, Super Sete e Timemania (conversão da planilha de 2026-11-07).
- A planilha tem linhas além dos concursos, com texto livre da Caixa no lugar do número do concurso (avisos e estimativas); o conversor as descarta.
- Dezenas por modalidade, como o lake as grava: Mega-Sena 6; Quina 5; Lotofácil 15; Lotomania 20; Timemania 7; Dia de Sorte 7; +Milionária 6 (os dois trevos não entram); Super Sete 7 (um dígito por coluna do volante); Dupla Sena 12 (os dois sorteios na mesma lista); Loteria Federal e Loteca sem dezenas (veja os cuidados de uso).

## Variáveis

| Coluna no lake | Na fonte | Tipo | Descrição | Unidade / códigos | Período |
|---|---|---|---|---|---|
| `concurso` | `Concurso` / `Extração` | inteiro | Número do concurso da modalidade; na Loteria Federal é o número da extração, que a planilha publica na coluna Extração. | — | — |
| `data_sorteio` | `Data Sorteio` / `Data do Sorteio` / `Data de apuração` | data | Data do sorteio (na Loteca, a data de apuração do concurso), publicada pela fonte como texto dd/mm/aaaa. | — | — |
| `dezenas` | `Bola1` / `Coluna 1` / `dezenas` | texto | Dezenas sorteadas, na ordem das colunas da planilha, com dois dígitos e separadas por vírgula e espaço (04, 05, 30, 33, 41, 52); nula na Loteria Federal e na Loteca, que não têm colunas de bolas. Na Dupla Sena traz os dois sorteios na mesma lista, e no Super Sete o dígito de cada coluna do volante. | — | — |
| `valor_arrecadacao_total` | `Arrecadação Total` / `Arrecadacao Total` | decimal | Arrecadação do concurso, em reais, com duas casas decimais; a fonte publica R$0,00 nos primeiros concursos de várias modalidades, e a coluna é nula na Loteria Federal, que não a tem. | R$ | — |
| `acumulou` | `Acumulado` / `Acumulado 7 acertos` / `Acumulado 6 acertos` / `Acumulado 6 acertos sorteio 1` / `Acumulado 6 acertos + 2 Trevos` / `Acumulado 14 Acertos` | lógico | Verdadeiro quando a coluna Acumulado da faixa principal vale Sim; só tem sentido no Dia de Sorte, na Dupla Sena, na Loteca e na +Milionária, em que a fonte publica Sim ou Não. Nas demais modalidades a fonte traz o valor acumulado em reais nessa coluna e o conversor grava sempre falso. | — | — |
| `valor_acumulado` | `valor_acumulado` | decimal | Reservada para o valor acumulado do prêmio principal; o conversor não a preenche e ela é nula em todas as linhas. | R$ | — |
| `valor_estimativa_premio` | `Estimativa Prêmio` / `Estimativa Premio` | decimal | Estimativa de prêmio informada pela fonte, em reais, com duas casas decimais; nula na Loteria Federal, que não a tem. | R$ | — |

## No lake

- Dataset `loterias/concursos`, particionado por `modalidade` (a partição não é coluna do Parquet); um Parquet por modalidade.
- O Parquet é tipado e os nomes e tipos das colunas vêm do contrato de colunas do fetcher (`contratos/concursos.columns.toml`): `concurso` é `int32`, `data_sorteio` é `date` (a fonte publica `dd/mm/aaaa`), os valores em reais são `decimal(18,2)` e `acumulou` é lógica. Um valor que não converte derruba o arquivo quando passa de 0,1% das linhas; uma coluna que o contrato não declara faz o arquivo falhar.
- O conversor localiza as colunas pelo nome normalizado (sem acento, minúsculas), porque os nomes variam entre as modalidades. Planilha sem a coluna do concurso (`Concurso` ou, na Loteria Federal, `Extração`) é erro do arquivo e nada é gravado; o mesmo vale para planilha sem colunas de bolas fora da Federal e da Loteca. Linha com número de concurso ilegível é descartada e contada no log; se passam de 1% das linhas, o arquivo inteiro é erro. Colunas que ele não reconhece não vão para o lake: ganhadores e rateio por faixa, cidade e UF dos ganhadores, Mês da Sorte, Time do Coração, trevos, jogos da Loteca, prêmios da Loteria Federal, acumulados de sorteios especiais e a observação.
- Valores em reais: o conversor remove `R$` e pontos de milhar e troca a vírgula decimal por ponto; `-` e vazio viram nulo. O resultado vai para `decimal(18,2)`.
- Concurso: texto convertido para inteiro; linha sem número de concurso é descartada.
- `dezenas` vazia (Loteria Federal e Loteca, que não têm colunas de bolas) é gravada como nula, e não mais como texto vazio.
- Se a leitura padrão da planilha falhar, o conversor tenta uma leitura alternativa (registrada em aviso).
- Nomes das versões anteriores do lake (texto e `double`): `arrecadacao_total` → `valor_arrecadacao_total`, `acumulado` → `acumulou` e `estimativa_premio` → `valor_estimativa_premio`; `data_sorteio` era texto `dd/mm/aaaa` e `dezenas` vazia era texto vazio. `concurso`, `data_sorteio`, `dezenas` e `valor_acumulado` mantêm o nome.

## Cuidados de uso

- **Lotomania em lake antigo.** Até a versão 0.2.2 do fetcher, o lake da Lotomania ficava vazio: a planilha traz células sem o atributo `r` (referência de coluna) e a leitura alternativa não as lia. Depois da correção, a Lotomania tem 2996 concursos (1 a 2996, conferido em 2026-11-09 na planilha de 2026-11-07). Num lake convertido antes da correção, reconverta a Lotomania: apague a pasta `loterias/concursos/modalidade=lotomania/` do lake antes de converter, porque só `--force` pode deixar arquivos antigos ao lado do novo (`lotomania.parquet`).
- **`acumulou` só vale em quatro modalidades.** Em Mega-Sena, Quina, Lotofácil, Super Sete e Timemania a coluna da fonte traz o valor acumulado em reais, e `acumulou` sai sempre falso (0 verdadeiros em 3082, 7161, 3823, 919 e 2464 concursos). Em Dia de Sorte, Dupla Sena, Loteca e +Milionária vale `Sim`/`Não` (951 de 1341, 2752 de 3029, 581 de 1280 e 403 de 405 concursos verdadeiros, conferido na amostra de 2026-11-07). Não use a coluna como indicador geral de acúmulo.
- **`valor_acumulado` é sempre nula**, mesmo onde a fonte publica o valor acumulado.
- **Zeros antigos.** Nos primeiros concursos de várias modalidades a fonte traz `R$0,00` em arrecadação e estimativa (Mega-Sena: 1069 concursos com arrecadação zero; Quina: 2055). Provavelmente é informação ausente, não zero real, mas a fonte não explica; trate com cuidado em somas e médias.
- **Dupla Sena** tem dois sorteios por concurso; `dezenas` junta os 12 números, sem marcar onde termina o primeiro sorteio. A ordem segue as colunas da planilha: as seis primeiras dezenas são do sorteio 1 e as seis seguintes, do sorteio 2.
- **Loteria Federal e Loteca** ficam sem `dezenas`: a Federal publica números de bilhete de seis dígitos nas colunas de prêmio, e a Loteca publica o resultado de 14 jogos (`Coluna 1`, `Coluna 2`, `Coluna do meio`).
- **Tipos.** `data_sorteio` é `date` (ordena e filtra como data) e os valores em reais são `decimal(18,2)`, exatos na soma; `dezenas` continua texto, com as dezenas separadas por vírgula e espaço.
- **Federal tem lacunas:** 6097 extrações para os números de 1 a 6115 (18 números ausentes na planilha, conferido em 2026-11-07).
- **Versão do dia.** A planilha é refeita a cada coleta; um concurso pode ser revisto pela Caixa e o lake guarda só a versão mais recente.

## Exemplos

Arrecadação anual da Mega-Sena, em R$ milhões, ignorando os concursos antigos com arrecadação zero:

```python
import polars as pl

c = pl.scan_parquet("lake/loterias/concursos/**/*.parquet", hive_partitioning=True)
por_ano = (
    c.filter((pl.col("modalidade") == "megasena") & (pl.col("valor_arrecadacao_total") > 0))
    .with_columns(pl.col("data_sorteio").dt.year().alias("ano"))
    .group_by("ano")
    .agg(
        (pl.col("valor_arrecadacao_total").sum() / 1e6).alias("arrecadacao_mi"),
        pl.len().alias("concursos"),
    )
    .sort("ano")
    .collect()
)
```

## Referências

- Portal de loterias da Caixa: https://loterias.caixa.gov.br
