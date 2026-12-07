# VM Quarantine

**Monitoraggio della conformità SSH e quarantena automatica delle macchine virtuali in OpenStack**

VM Quarantine è un progetto di sicurezza cloud sviluppato in Python, distribuito con un plugin DevStack e integrato nella dashboard Horizon. Verifica periodicamente la configurazione SSH di una macchina virtuale Debian, individua le violazioni delle politiche di sicurezza e, in modalità REAL, richiede automaticamente l'isolamento della VM mediante OpenStack Neutron. L'amministratore può consultare i risultati, arrestare il monitoraggio e ripristinare la configurazione di rete originale da Horizon.

Il problema affrontato è la separazione tra la sicurezza interna di una macchina virtuale e la sicurezza della rete cloud. Una VM può avere una configurazione SSH non conforme pur essendo normalmente raggiungibile attraverso i Security Group. Senza un meccanismo che colleghi queste due dimensioni, l'amministratore deve individuare il problema e intervenire manualmente sulla rete.

Un esempio è quello della demo: una Debian inizialmente conforme viene sottoposta a una modifica controllata della configurazione `PermitRootLogin`. Il sistema rileva la violazione SSH-03, valida il report e sostituisce il Security Group originale con `quarantine-sg`. La comunicazione attraverso la porta di rete viene bloccata secondo le regole del gruppo, mentre l'amministratore può utilizzare la console Horizon per intervenire sulla VM. Il ripristino riapplica i Security Group originali; la correzione della configurazione SSH rimane un'operazione distinta.

### Cosa aggiunge a OpenStack

OpenStack mette a disposizione le API per gestire le istanze, le porte e i Security Group. VM Quarantine introduce un collegamento automatico tra la verifica delle configurazioni interne della VM e la risposta a livello di rete:

- **Controlla la configurazione SSH effettiva**, confrontandola con quattro politiche dichiarate in YAML.
- **Valida i report** prima di prendere decisioni, verificando identità, timestamp, parametri, gravità e coerenza dei risultati.
- **Isola automaticamente la VM** in modalità REAL in presenza di violazioni critiche e di un report valido acquisito dalla VM autorizzata.
- **Rende l'isolamento reversibile**, conservando i Security Group originali prima delle modifiche e verificando il ripristino.
- **Integra il controllo in Horizon**, attraverso un pannello dedicato con START, STOP, report e RESTORE.
- **Notifica gli eventi via e-mail**, evitando notifiche duplicate delle stesse violazioni in DRY RUN.
- **Separa i privilegi**, mantenendo distinta la raccolta delle informazioni, la gestione del monitoraggio e l'esecuzione delle operazioni privilegiate.

Non è un sistema di rilevamento delle intrusioni general-purpose: verifica specifiche politiche di configurazione SSH e attiva una risposta di contenimento.

---

## Indice

1. [Come funziona](#1-come-funziona)
2. [Ambiente utilizzato](#2-ambiente-utilizzato)
3. [Installazione](#3-installazione)
4. [Uso](#4-uso)
5. [Configurazione](#5-configurazione)
6. [Demo con una VM Debian](#6-demo-con-una-vm-debian)
7. [Scelte di sicurezza](#7-scelte-di-sicurezza)
8. [Struttura della repo e test](#8-struttura-della-repo-e-test)

---

## 1. Come funziona

### Architettura

Il progetto adotta un approccio **agent-based**: un agente Python installato nella Debian legge la configurazione SSH dall'interno del sistema operativo. L'host Ubuntu ospita DevStack, Horizon e i servizi di controllo.

```mermaid
flowchart TD
    H[Horizon: pannello VM Quarantine] -->|HTTP| V[views.py]
    V -->|Unix Socket| C[monitor_control.py]
    C -->|systemd| M[monitor_loop.sh]
    M --> CC[Compliance Controller]
    CC -->|SSH autenticato| A[Compliance Agent nella Debian]
    A --> S[sshd -T]
    A --> P[Policy Engine]
    P -->|Report JSON via SSH| CC
    CC --> R[last_report.json]
    R --> V
    CC -->|REAL| G[Gestore privilegiato]
    C -->|RESTORE| G
    G -->|OpenStack SDK| N[Neutron: porte e Security Group]
    CC --> E[Notifiche email]
    V -->|API Horizon| N
```

Il diagramma rappresenta le responsabilità dei componenti; il report dell'agente ritorna attraverso la connessione SSH avviata dal Controller, non mediante un servizio HTTP nella Debian.

### I processi e i componenti

| Componente | Dove opera | Responsabilità |
|---|---|---|
| Horizon / Django | Host Ubuntu | Interfaccia web, autenticazione e autorizzazione delle richieste. |
| `vm-quarantine-control.service` | Host Ubuntu | Riceve i comandi locali e gestisce monitoraggio e ripristino. |
| `vm-quarantine-monitor.service` | Host Ubuntu | Esegue periodicamente il Compliance Controller. |
| `vm-quarantine-agent.service` | Host Ubuntu | Mantiene il servizio SSH Agent dedicato alle chiavi. |
| Compliance Agent | VM Debian | Legge la configurazione SSH e genera il report. |
| Policy Engine | VM Debian | Confronta la configurazione rilevata con le policy YAML. |
| Gestore privilegiato | Host Ubuntu | Esegue le operazioni REAL sulla VM e sulla porta autorizzate. |

**SSH Agent e Compliance Agent sono componenti differenti.** Il primo gestisce le chiavi usate per l'autenticazione SSH; il secondo verifica le politiche di sicurezza dentro la Debian.

### Come comunicano le parti

L'utente utilizza Horizon. Django associa l'URL richiesto alla funzione in `views.py`, verifica i permessi e, per i comandi di controllo, contatta il servizio locale tramite il socket `/run/vm-quarantine-control/control.sock`.

Il servizio riceve un comando JSON tra `start`, `stop`, `status` e `restore`. Verifica le credenziali Linux del processo chiamante tramite `SO_PEERCRED`, quindi esegue soltanto le operazioni previste.

Il monitor avvia il Controller, che raggiunge Debian attraverso SSH utilizzando il namespace di rete, l'utente, la chiave e gli altri parametri indicati nella configurazione protetta della VM. L'agente viene eseguito su richiesta: non è un demone di monitoraggio permanente dentro Debian.

### Interconnessione con OpenStack

- **Keystone:** autentica le connessioni ai servizi OpenStack. Il gestore privilegiato utilizza credenziali applicative configurate durante il deployment.
- **Nova:** permette di identificare la macchina virtuale e verificarne l'identità.
- **Neutron:** gestisce le porte di rete e i Security Group. Il progetto usa le API di rete per verificare e modificare le associazioni dei gruppi.
- **Horizon:** ospita il pannello nel gruppo Compute del dashboard Project e permette all'amministratore di controllare il sistema.
- **Metadata service:** fornisce all'agente l'UUID e il nome della VM, attraverso i metadata OpenStack.

Il progetto usa `openstacksdk` e le API utilizzate da Horizon per interagire con OpenStack. Non richiede una modifica del codice dei servizi Nova o Neutron.

### Il funzionamento, passo per passo

1. **Avvio.** L'utente preme START in Horizon. Il servizio di controllo avvia il monitor mediante `systemctl --user`.
2. **Controllo dello stato di rete.** Il Controller verifica lo stato del gestore protetto e lo confronta con lo stato rilevato da Neutron. Se la VM è già isolata, non tenta nuove connessioni SSH. Se gli stati non sono coerenti, interrompe il controllo.
3. **Acquisizione.** Il Controller verifica il socket SSH Agent e la presenza di chiavi caricate, quindi esegue il wrapper dell'agente nella Debian tramite una connessione SSH autenticata.
4. **Rilevamento.** Il Compliance Agent usa `/usr/sbin/sshd -T` per leggere la configurazione effettiva risultante dai file di OpenSSH. Il Policy Engine confronta i quattro parametri con quelli attesi. Il comando legge la configurazione su disco: non dimostra da solo che un demone già avviato abbia ricaricato le modifiche.
5. **Generazione del report.** L'agente produce un JSON con UUID, nome, timestamp, stato complessivo, risultati delle policy e violazioni.
6. **Validazione.** Il Controller verifica la struttura del report, l'identità della VM, la freschezza del timestamp (tolleranza di 300 secondi), l'elenco delle policy e la coerenza di valori, gravità, stati e violazioni. I valori attesi vengono ricavati dalla copia locale delle policy, non considerati affidabili solo perché presenti nel report remoto.
7. **Pubblicazione.** Solo un report validato e acquisito dalla VM viene scritto in `last_report.json` per Horizon. Un report fornito tramite standard input può essere analizzato ma non autorizza operazioni Neutron.
8. **Decisione.** In caso di stato UNKNOWN non viene applicata la quarantena. Se sono presenti violazioni critiche e il report è valido, il Controller simula l'operazione in DRY RUN oppure richiama il gestore privilegiato in REAL.
9. **Isolamento.** Il gestore conserva la configurazione originale e applica esclusivamente il gruppo di quarantena alla porta autorizzata. I Security Group originali non vengono eliminati da Neutron.
10. **Notifica.** In REAL, il Controller tenta l'invio della notifica `QUARANTINE_APPLIED` dopo il completamento riuscito del comando di quarantena. Un fallimento dell'e-mail non annulla l'isolamento.
11. **Ripetizione.** Al termine del controllo lo script attende 60 secondi prima di avviare il successivo.

### Perché 60 secondi

Il polling con una pausa di 60 secondi rappresenta un compromesso progettuale tra rapidità del rilevamento e frequenza delle connessioni SSH e delle richieste OpenStack. Non è un requisito di OpenStack né un valore ottenuto mediante benchmark. L'intervallo effettivo comprende anche la durata di esecuzione del controllo.

### Le politiche SSH

| ID | Parametro | Valore atteso | Gravità |
|---|---|---|---|
| SSH-01 | `pubkeyauthentication` | `yes` | critical |
| SSH-02 | `passwordauthentication` | `no` | critical |
| SSH-02B | `kbdinteractiveauthentication` | `no` | critical |
| SSH-03 | `permitrootlogin` | `no` | critical |

Le policy sono state scelte per limitare le modalità di autenticazione e impedire l'accesso diretto come root. Non garantiscono da sole la sicurezza complessiva della VM.

### Gli stati del sistema

La conformità SSH, lo stato della rete e lo stato del monitoraggio sono tre informazioni distinte.

| Dimensione | Stato | Significato |
|---|---|---|
| Conformità | `COMPLIANT` | Tutte le policy controllate risultano rispettate. |
| Conformità | `NON_COMPLIANT` | È presente una violazione e nessuna policy è UNKNOWN. |
| Conformità | `UNKNOWN` | Almeno un parametro non è disponibile. |
| Rete | `NOT_QUARANTINED` | Il gruppo di quarantena non è applicato secondo il controllo operativo. |
| Rete | `QUARANTINED` | La VM risulta isolata secondo le verifiche di rete. |
| Rete | `PARTIAL` / `INCONSISTENT` | Stato anomalo che richiede verifica; il Controller non prosegue automaticamente. |
| Monitor | `active` / `inactive` | Servizio di monitoraggio attivo o inattivo. |

```text
VM conforme ──► violazione critica ──► quarantena REAL
                                           │
                                      STOP / RESTORE
                                           │
                              configurazione di rete originale
                                           │
                               correzione SSH separata
                                           ▼
                                      VM conforme
```

### Perché JSON e YAML

YAML permette di separare le politiche dichiarative dalla logica Python. JSON viene utilizzato per i report, la configurazione protetta, i backup e lo stato delle notifiche. Non è previsto un database dedicato nella versione attuale: i file locali sono sufficienti per il perimetro dimostrativo di una VM autorizzata. La scrittura atomica dei report e dello stato delle notifiche evita di pubblicare file parzialmente scritti; il lock sulle notifiche serializza gli aggiornamenti concorrenti.

---

## 2. Ambiente utilizzato

| Elemento | Configurazione |
|---|---|
| Host | Ubuntu 24.04, ambiente Linux |
| Cloud | OpenStack tramite DevStack, nodo di laboratorio singolo |
| Dashboard | Horizon, Django e Apache |
| VM monitorata | Debian, nome dimostrativo `vm-security-compliance` |
| Immagine di default dello script demo | `debian-13-cloud` |
| Flavor di default dello script demo | `ds512M` |
| Rete di default dello script demo | `private` |
| Linguaggio | Python 3 con virtual environment |
| Dipendenze | `openstacksdk`, `PyYAML`, `apprise==2.1.0` |
| Gestione dei processi | systemd, servizi utente |
| Comunicazione locale | Unix Domain Socket |
| Comunicazione con il guest | OpenSSH, chiavi ED25519 nella procedura di provisioning |
| Persistenza | File JSON, configurazioni YAML, log e journal |

I nomi dell'immagine, del flavor e della rete sono valori predefiniti degli script, non requisiti universali né risorse necessariamente già disponibili in una nuova installazione. Le specifiche hardware, la release esatta OpenStack e il backend Neutron non sono indicati senza una verifica dell'ambiente effettivo.

---

## 3. Installazione

### Requisiti preliminari

La procedura seguente descrive gli script presenti nel repository; non costituisce una certificazione di installazione da zero su ogni ambiente. Utilizzare un host di laboratorio dedicato e seguire la [documentazione ufficiale di DevStack](https://docs.openstack.org/devstack/latest/).

- Ubuntu compatibile con la release DevStack scelta, Horizon abilitato, Nova, Neutron e Keystone funzionanti.
- Utente DevStack `stack` e un utente Linux separato per i servizi VM Quarantine, diverso da `stack` e da `root`.
- Permessi di installazione per le operazioni amministrative previste dagli script.
- Immagine cloud Debian con cloud-init, flavor e rete disponibili nel progetto di prova.
- Connettività dal namespace di rete autorizzato verso la VM prima della quarantena.
- Accesso amministrativo alla console della VM e credenziali OpenStack valide.

### Installazione tramite DevStack

Come utente `stack`, secondo la procedura di preparazione di DevStack:

```bash
git clone https://opendev.org/openstack/devstack
cd devstack
```

Aggiungere al proprio `local.conf` già configurato (nella sezione `[[local|localrc]]`):

```ini
enable_plugin vm-quarantine https://github.com/gcennamo8-crypto/VM-Quarantine main
VMQ_RUNTIME_USER=vmq-monitor
```

`vmq-monitor` è un esempio: l'account deve esistere già ed essere predisposto correttamente. Non è l'utente `vm-monitor` che verrà creato dentro la Debian. Mantenere le impostazioni di rete, password e servizi richieste dalla propria installazione DevStack; non usare password di esempio in ambienti reali.

```bash
./stack.sh
```

Il plugin [`devstack/plugin.sh`](devstack/plugin.sh) integra il deployment nelle fasi di DevStack:

| Fase | Operazioni |
|---|---|
| `stack pre-install` | Verifica l'utente runtime e Horizon; installa i prerequisiti Python e SSH. |
| `stack install` | Crea `.venv`, installa le dipendenze, prepara le directory e installa il gestore privilegiato. |
| `stack post-config` | Prepara lo stato delle notifiche, installa le unità systemd utente e integra il pannello Horizon. |
| `stack extra` | Abilita il linger, avvia SSH Agent e servizio di controllo, mantiene disattivato il monitor e riavvia Apache. |
| `unstack` | Arresta i servizi del progetto. |
| `clean` | Disabilita le unità e rimuove i collegamenti del pannello Horizon, preservando i backup protetti. |

**L'installazione dell'host non conclude la configurazione della VM.** Prima di avviare il monitor occorre preparare il guest, le chiavi, la configurazione target e le autorizzazioni.

### Preparazione del guest e delle chiavi

La procedura demo utilizza due chiavi pubbliche ED25519 differenti: una amministrativa e una dedicata al monitoraggio. Generarle come utente runtime nell'ambiente previsto dagli script, conservando le chiavi private con permessi restrittivi e utilizzando una passphrase.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/vm-quarantine-key
ssh-keygen -t ed25519 -f ~/.ssh/vm-quarantine-monitor-key
```

Non sovrascrivere chiavi esistenti. Non pubblicare le chiavi private nel repository.

Dal clone del progetto, con le credenziali OpenStack del progetto demo caricate e l'ambiente utente predisposto, eseguire:

```bash
bash scripts/setup_demo.sh
```

Lo script controlla immagine e flavor, crea `quarantine-sg` eliminandone le regole predefinite, crea `vmq-demo-access`, genera i dati cloud-init e avvia la VM Debian. Le regole SSH e ICMP del gruppo di accesso vengono limitate all'indirizzo sorgente ricavato dal namespace di rete previsto. Lo script rifiuta una VM o un gruppo di quarantena con nome già presente; eventuali risorse create prima di un errore devono essere verificate prima di riprovare.

Il cloud-init generato da [`deployment/guest/generate_cloud_init.py`](deployment/guest/generate_cloud_init.py) installa l'agente e le dipendenze dentro `/opt/vm-quarantine-agent`, crea l'utente guest `vm-monitor`, configura le quattro policy SSH e associa alla chiave di monitoraggio un comando forzato e restrizioni. Il wrapper è protetto e il sudoers del guest permette soltanto l'esecuzione prevista. La procedura valida la configurazione SSH e controlla che il primo report sia COMPLIANT.

Verificare il messaggio `VMQ_GUEST_READY` nella console della VM prima di proseguire. Per l'accesso amministrativo alla console può essere necessaria una configurazione specifica dell'immagine cloud.

### Configurazione della VM autorizzata

Lo script [`deployment/host/configure_target.sh`](deployment/host/configure_target.sh) individua UUID, porta, IP, namespace, chiavi e Security Group; genera le autorizzazioni sudoers e le credenziali applicative; verifica l'autenticazione Keystone.

Con le credenziali del progetto demo e i privilegi amministrativi richiesti, dalla directory del repository:

```bash
bash deployment/host/configure_target.sh \
  vm-security-compliance vmq-monitor quarantine-sg --test
```

La modalità `--test` valida la configurazione e rimuove le credenziali temporanee al termine. Dopo una verifica positiva, per installare la configurazione:

```bash
bash deployment/host/configure_target.sh \
  vm-security-compliance vmq-monitor quarantine-sg --apply
```

Sostituire `vmq-monitor` con l'utente runtime effettivo. La modalità `--apply` rifiuta di sovrascrivere i file di configurazione già presenti. Un cambio di VM richiede una riconfigurazione amministrativa controllata e la gestione delle vecchie credenziali; non eliminare i backup per aggirare i controlli.

| File installato | Permessi previsti |
|---|---|
| `/etc/vm-quarantine-target.json` | root:root, 0644 |
| `/etc/vm-quarantine/openstack.env` | root:root, 0600 |
| `/etc/sudoers.d/vm-quarantine-target` | root:root, 0440 |

### Verifica prima dell'avvio

Come utente runtime, verificare i servizi:

```bash
systemctl --user status vm-quarantine-agent.service
systemctl --user status vm-quarantine-control.service
systemctl --user is-active vm-quarantine-monitor.service
```

Il monitor deve inizialmente risultare inattivo. Recuperare il percorso del socket SSH Agent dalla configurazione target e caricare la chiave dedicata usando `ssh-add` nel relativo ambiente. Verificare anche la chiave host della Debian tramite un canale fidato e predisporre `known_hosts`: il Controller utilizza `StrictHostKeyChecking=yes` e non accetta automaticamente host sconosciuti.

```bash
export SSH_AUTH_SOCK="$(PYTHONPATH=src .venv/bin/python -c 'from target_config import load_target; print(load_target()["ssh_auth_sock"])')"
ssh-add ~/.ssh/vm-quarantine-monitor-key
ssh-add -l
```

Questi comandi presuppongono che la configurazione target sia installata e che il percorso della chiave corrisponda a quello generato. La passphrase viene inserita interattivamente, non salvata nel codice. Dopo un riavvio controllare nuovamente la disponibilità delle identità SSH.

Aprire Horizon e verificare la presenza del pannello `Project → Compute → VM Quarantine`. Usare inizialmente DRY RUN. Per il ripristino e la modalità REAL verificare anche la configurazione del gestore privilegiato e l'accesso alla console.

---

## 4. Uso

### Pannello Horizon

| Operazione | Effetto |
|---|---|
| START | Richiede l'avvio del monitoraggio. |
| STOP | Arresta il monitoraggio, senza rimuovere la quarantena. |
| Stato | Mostra se il monitor è attivo e la modalità configurata. |
| Report | Mostra l'ultimo report SSH validato e le quattro policy. |
| VM in quarantena | Interroga Neutron per mostrare le istanze isolate o parzialmente isolate. |
| RESTORE | Richiede il ripristino della VM autorizzata, con controllo del ruolo admin. |

L'ultimo report può riferirsi al momento precedente all'isolamento: non è una prova dello stato corrente della rete o della configurazione guest. La dashboard consulta Neutron separatamente per visualizzare la quarantena.

### Endpoint del pannello Django

Gli endpoint sono relativi alla base del pannello Horizon, normalmente `/project/vm_quarantine/`. Non costituiscono un'API REST autonoma registrata nel catalogo Keystone. Sono protetti dall'autenticazione e dalle autorizzazioni del pannello.

| Metodo | Percorso relativo | Funzione |
|---|---|---|
| GET | `/` | `IndexView` |
| GET | `status/` | `monitor_status` |
| POST | `start/` | `monitor_start` |
| POST | `stop/` | `monitor_stop` |
| GET | `report/` | `monitor_report` |
| GET | `quarantined/` | `quarantined_instances` |
| POST | `restore/` | `restore_instance` |

Le richieste di modifica usano POST; RESTORE richiede il ruolo `openstack.roles.admin` e l'UUID autorizzato. Il permesso Compute è verificato per gli endpoint. La protezione CSRF dipende dall'integrazione Django/Horizon e dalla configurazione del deployment. Un'operazione locale fallita può restituire HTTP 503; un UUID non autorizzato produce HTTP 403.

### Uso da terminale

Eseguire i comandi sul sistema corretto. Per leggere la configurazione nel guest Debian:

```bash
sudo /usr/sbin/sshd -T | grep -E '^(pubkeyauthentication|passwordauthentication|kbdinteractiveauthentication|permitrootlogin) '
```

Come utente runtime sull'host, dalla directory del repository, con le credenziali OpenStack e il socket SSH Agent corretti:

```bash
.venv/bin/python src/compliance_controller.py --fetch --notify
```

Questo comando acquisisce il report, lo valida e usa la modalità DRY RUN per l'eventuale richiesta di quarantena. Per lo stato del gestore protetto, se il sudoers installato lo autorizza:

```bash
sudo -n /opt/vm-quarantine/run_manager.sh status
```

Per consultare il monitor:

```bash
journalctl --user -u vm-quarantine-monitor.service -n 50 --no-pager
```

### DRY RUN e REAL

La modalità DRY RUN è stata introdotta principalmente per le attività di sviluppo, test e collaudo del sistema. Consente di verificare il corretto rilevamento delle violazioni, il processo decisionale del Compliance Controller e, se abilitate, le notifiche, senza modificare realmente i Security Group della macchina virtuale. In questo modo è possibile verificare il funzionamento del sistema senza compromettere la connettività della VM mediante l'applicazione della quarantena. Per questo motivo è stata scelta come modalità predefinita.

| Modalità | Rilevamento | Notifica | Modifica Security Group |
|---|---|---|---|
| DRY RUN | Sì | Per violazioni critiche con notifiche abilitate | No |
| REAL | Sì | Tentata dopo l'applicazione riuscita | Sì |

La modalità predefinita dell'unità systemd è `dry-run`. REAL deve essere configurata consapevolmente nell'unità o in un override amministrato. START non cambia da solo la modalità.

Per un test controllato, dopo aver fermato il monitor e verificato la configurazione di sicurezza e la console di recupero, l'utente runtime può configurare l'override:

```bash
systemctl --user edit vm-quarantine-monitor.service
```

```ini
[Service]
Environment=VMQ_MODE=real
```

```bash
systemctl --user daemon-reload
systemctl --user show vm-quarantine-monitor.service -p Environment
```

Premere START da Horizon soltanto dopo le verifiche. Per tornare alla simulazione impostare `VMQ_MODE=dry-run` nell'override e ricaricare systemd a monitor fermo.

---

## 5. Configurazione

### Politiche SSH

File [`config/ssh-policies.yaml`](config/ssh-policies.yaml):

```yaml
policies:
  SSH-01:
    parameter: pubkeyauthentication
    expected: "yes"
    severity: critical
  SSH-02:
    parameter: passwordauthentication
    expected: "no"
    severity: critical
  SSH-02B:
    parameter: kbdinteractiveauthentication
    expected: "no"
    severity: critical
  SSH-03:
    parameter: permitrootlogin
    expected: "no"
    severity: critical
```

La copia delle policy sull'host e quella installata nel guest devono essere coerenti. La modifica del YAML non cambia direttamente la configurazione SSH della Debian. L'insieme dei parametri acquisiti dall'agente è definito nel codice: aggiungere una nuova policy può richiedere anche un aggiornamento dell'agente.

### Politica di quarantena

File [`config/security-groups.yaml`](config/security-groups.yaml):

```yaml
quarantine:
  security_group: quarantine-sg
  policy:
    ingress: deny
    egress: deny
  administrative_access:
    ssh_enabled: false
    access_method: horizon_console
```

Il gruppo di quarantena deve essere privo delle regole che consentono il traffico in entrata e in uscita. Il YAML descrive il comportamento atteso: non crea il gruppo né modifica direttamente Neutron. La console Horizon è un canale di amministrazione separato dalla connessione SSH attraverso la porta della VM.

### Configurazione protetta della VM

Il file `/etc/vm-quarantine-target.json` viene generato durante il deployment. Contiene:

| Chiave | Significato |
|---|---|
| `vm_id`, `vm_name` | Identità autorizzata della VM. |
| `port_id` | UUID della porta Neutron autorizzata. |
| `quarantine_sg` | UUID del Security Group di quarantena. |
| `vm_ip` | Indirizzo IPv4 della VM. |
| `vm_user` | Utente SSH nel guest. |
| `host_user` | Utente runtime dell'host. |
| `network_namespace` | Namespace utilizzato per raggiungere la VM. |
| `ssh_key` | Percorso della chiave SSH dedicata. |
| `ssh_auth_sock` | Percorso del socket SSH Agent autorizzato. |

`target_config.py` verifica che il file sia regolare, appartenga a root, non sia scrivibile da gruppo o altri e non venga aperto seguendo un link simbolico. Normalizza gli UUID, valida IPv4 e controlla i percorsi assoluti. I valori vengono mantenuti in una struttura non modificabile e caricati una volta per processo.

### Variabili di deployment

| Variabile | Default / uso |
|---|---|
| `VMQ_RUNTIME_USER` | Obbligatoria per il plugin; account separato. |
| `VMQ_VM_NAME` | `vm-security-compliance` |
| `VMQ_IMAGE_NAME` | `debian-13-cloud` |
| `VMQ_QUARANTINE_GROUP` | `quarantine-sg` |
| `VMQ_FLAVOR` | `ds512M`, script demo. |
| `VMQ_NETWORK` | `private`, script demo. |
| `VMQ_MODE` | `dry-run`, modalità del monitor. |
| `VMQ_DEVSTACK_DIR` | Percorso DevStack usato dal monitor; fallback `/opt/stack/devstack`. |

Alcuni valori sono già configurabili nella versione attuale. Il nome del gruppo è anche usato direttamente in parti dell'integrazione Horizon e nella configurazione YAML: non cambiare soltanto una variabile senza verificare la coerenza dei componenti.

### Notifiche e-mail

Il modulo `notifier.py` legge il file `~/.config/vm-quarantine/email.env` dell'utente che lo esegue. Creare la directory con permessi restrittivi e il file con permessi 0600:

```dotenv
GMAIL_ADDRESS=indirizzo@example.com
GMAIL_APP_PASSWORD=PASSWORD_APPLICATIVA_DA_CONFIGURARE
NOTIFY_EMAIL=destinatario@example.com
```

Sono segnaposto, non credenziali reali. Configurare una password applicativa Gmail se l'account la supporta. Non aggiungere il file a GitHub.

```bash
chmod 600 ~/.config/vm-quarantine/email.env
.venv/bin/python src/notifier.py
```

Il secondo comando invia una notifica di test. In DRY RUN, lo stato persistente delle notifiche è salvato soltanto dopo la conferma di invio, così un fallimento può essere ritentato. Quando un report valido torna COMPLIANT lo stato precedente viene azzerato se le notifiche sono abilitate.

### File di runtime

| Percorso | Funzione |
|---|---|
| `/run/vm-quarantine-control/control.sock` | Canale locale tra Horizon e servizio di controllo. |
| `/var/lib/vm-quarantine-reports/last_report.json` | Ultimo report validato pubblicato. |
| `/var/lib/vm-quarantine/` | Backup della configurazione di rete. |
| `state/notification_state.json` | Stato delle notifiche per VM. |
| `state/.notification.lock` | Lock sulle operazioni di aggiornamento delle notifiche. |
| `/var/log/vm-quarantine/events.log` | Eventi registrati dal logger del gestore Python. |
| `/opt/vm-quarantine/run_manager.sh` | Wrapper installato del gestore privilegiato. |

Il socket e i file runtime sono generati sul sistema e non devono essere copiati nel repository. `logger.py` usa una rotazione con limite nominale di 1 MB e tre backup; il monitor e i servizi systemd producono inoltre output consultabile tramite journal.

---

## 6. Demo con una VM Debian

La dimostrazione riproduce il ciclo rilevamento, quarantena e ripristino di una VM di laboratorio. Utilizzare esclusivamente l'istanza di prova autorizzata, senza dati o servizi di produzione.

Lo script [`scripts/demo.sh`](scripts/demo.sh) accompagna l'operatore nelle diverse fasi. Non applica direttamente la quarantena: l'isolamento deve essere richiesto automaticamente dal Controller quando il monitor è in REAL.

Come utente runtime, con chiave caricata, target configurato e monitor predisposto:

```bash
bash scripts/demo.sh
```

| Voce del menu | Operazione |
|---|---|
| 1 | Controlli preliminari: VM, Security Group, modalità, SSH Agent. |
| 2 | Visualizza il report del Compliance Agent. |
| 3 | START da Horizon e verifica del servizio. |
| 4 | Visualizza log recenti e stato Neutron. |
| 5 | Introduzione controllata della violazione SSH-03. |
| 6 | STOP da Horizon. |
| 7 | RESTORE da Horizon e verifica dello stato. |
| 8 | Correzione della policy SSH-03 e verifica del report. |
| 9 | Verifica finale. |
| 0 | Uscita dal menu (non arresta automaticamente il monitor). |

### Esecuzione della dimostrazione

1. Verificare che la VM sia COMPLIANT, raggiungibile e NOT_QUARANTINED, e che il monitor sia configurato in REAL.
2. Avviare il monitoraggio da Horizon e controllare il report iniziale.
3. Tramite l'accesso amministrativo alla Debian, modificare soltanto la policy SSH-03 nel file `/etc/ssh/sshd_config.d/00-vm-quarantine.conf`, secondo le istruzioni della voce 5 dello script. La demo simula una non conformità del file senza ricaricare il demone SSH, per non attivare effettivamente una configurazione meno restrittiva. Verificare la sintassi con `sshd -t`.
4. Al successivo controllo, osservare il report NON_COMPLIANT e la richiesta di quarantena. Verificare lo stato Neutron e l'eventuale notifica e-mail.
5. Verificare che una nuova connessione SSH attraverso la porta isolata non sia disponibile. Utilizzare la console per gli interventi amministrativi.
6. Arrestare il monitor e richiedere RESTORE da Horizon. Verificare che il gruppo originale sia stato ripristinato.
7. Correggere la policy SSH-03 secondo la voce 8, riportandola al valore `no`. Eseguire il controllo finale.

### Risultato atteso

| Verifica | Prima | In quarantena | Dopo RESTORE e correzione |
|---|---|---|---|
| Policy SSH-03 | COMPLIANT | NON_COMPLIANT nell'ultimo report | COMPLIANT al nuovo controllo |
| Security Group | Originale | `quarantine-sg` | Originale |
| Nuove connessioni SSH | Raggiungibili se autorizzate | Bloccate secondo le regole | Raggiungibili se autorizzate |
| Stato Neutron | NOT_QUARANTINED | QUARANTINED | NOT_QUARANTINED |
| Monitor | Attivato per la demo | Può restare attivo | Inattivo al termine |

Un collaudo end-to-end precedente ha verificato rilevamento della violazione SSH-03, isolamento reale, blocco SSH, notifica e ripristino da Horizon. La tabella descrive anche gli esiti attesi dalla procedura dimostrativa corrente: non equivale a una nuova esecuzione integrale del deployment aggiornato.

**Il ripristino dei Security Group non corregge la policy SSH violata.** Riavviare il monitor senza correggere la configurazione potrebbe produrre una nuova quarantena.

---

## 7. Scelte di sicurezza

- **Principio del minimo privilegio.** Horizon richiede operazioni al servizio locale invece di eseguire direttamente comandi amministrativi arbitrari. L'utente runtime è separato da root e dall'utente Horizon; il guest utilizza un account di monitoraggio dedicato.
- **Unix Socket.** I due processi risiedono sullo stesso host Ubuntu, quindi non occorre esporre una nuova porta TCP. Il servizio controlla le credenziali del processo chiamante tramite `SO_PEERCRED`, oltre ai permessi del socket. L'UID Linux identifica il processo Horizon, non direttamente l'utente web: il controllo dei ruoli web avviene in Django/Horizon.
- **Comandi limitati.** Il servizio locale accetta soltanto START, STOP, STATUS e RESTORE. Le operazioni privilegiate sono demandate a wrapper e configurazioni protette.
- **Autenticazione SSH.** Chiavi dedicate, passphrase, SSH Agent, `BatchMode=yes`, `IdentitiesOnly=yes` e controllo rigoroso della chiave host. L'utente guest di monitoraggio dispone di un comando forzato per limitare le operazioni eseguibili.
- **Identità della VM.** UUID, nome e risorse autorizzate sono associati al target protetto. L'UUID non è ricavato unicamente da un input dell'utente o dal nome della macchina.
- **Validazione indipendente del report.** Il Controller ricostruisce i risultati attesi sulla base delle policy locali, controlla il timestamp e rifiuta incongruenze. Un JSON ricevuto da stdin non autorizza l'isolamento.
- **Contenimento a livello di rete.** Il gruppo di quarantena sostituisce i Security Group precedenti, anziché aggiungersi a regole permissive che potrebbero continuare a consentire traffico.
- **Backup e ripristino.** La configurazione originale viene conservata prima della modifica; gli errori non devono provocare l'eliminazione prematura del backup. Il ripristino verifica le risorse e l'esito prima di rimuovere il backup.
- **Arresto prima del ripristino.** Il servizio di controllo ferma il monitor e verifica che non sia attivo prima di richiedere RESTORE, riducendo il rischio di una nuova quarantena durante l'operazione.
- **Scrittura atomica.** Report e stato delle notifiche vengono scritti in un file temporaneo, sincronizzati e sostituiti con `os.replace()`. Horizon non deve leggere un JSON scritto soltanto in parte.
- **Protezione dei segreti.** Credenziali applicative, chiavi private e password e-mail devono rimanere fuori da Git. I permessi dei file limitano lettura e scrittura ai soggetti previsti.
- **Notifiche non duplicate.** In DRY RUN la firma delle violazioni è costituita dagli identificativi delle policy critiche ordinati. Il lock evita aggiornamenti concorrenti dello stato e l'invio riuscito viene memorizzato.
- **Avvio esplicito.** L'installazione avvia i servizi di supporto ma mantiene il monitor disabilitato all'avvio. La modalità iniziale è DRY RUN.

### Portabilità del plugin e requisiti di installazione

Il plugin è stato progettato e collaudato in ambiente DevStack. L'utilizzo di un Unix Socket rappresenta una scelta di sicurezza, poiché evita l'esposizione di servizi sulla rete. Tuttavia, l'attuale implementazione richiede alcuni adattamenti per essere installata in ambienti OpenStack differenti.

Horizon e il servizio di controllo devono poter accedere allo stesso Unix Socket locale. Nell'architettura dimostrativa entrambi sono sull'host Ubuntu. Non è necessario che l'installazione avvenga sul computer originale dello sviluppatore, ma è necessario rispettare le condizioni di comunicazione e autorizzazione.

In particolare, il servizio autorizza l'UID dell'utente Linux `stack`. In un'installazione in cui Horizon è eseguito come `www-data`, o con un altro account, occorre adattare in modo coerente l'identità autorizzata, i permessi del socket e la configurazione del servizio. Installazioni con Horizon e servizio di controllo su host separati non sono supportate direttamente dall'architettura Unix Socket corrente. Anche container o namespace filesystem differenti richiedono un accesso condiviso al socket opportunamente protetto.

Il deployment recente rende già configurabili alcuni elementi, tra cui l'utente runtime, il percorso DevStack e i dati della VM target. Rimangono dipendenze specifiche dell'ambiente, come il nome dell'account Horizon autorizzato, i percorsi locali, la gestione systemd, il namespace di rete e l'integrazione del pannello con Apache/Horizon.

Una possibile evoluzione futura consiste nel rendere configurabili anche questi parametri, predisporre procedure per topologie distribuite e verificare il plugin su ulteriori release e configurazioni OpenStack. L'obiettivo è migliorare la portabilità senza compromettere la separazione dei privilegi e l'autorizzazione delle operazioni.

### Limiti noti

- **Singola VM autorizzata e singola porta nel gestore protetto.** La configurazione target attuale non costituisce una gestione generica di tutte le VM di tutti i tenant. La vista Horizon può elencare più istanze, ma il ripristino è limitato al target autorizzato.
- **Approccio agent-based.** Richiede accesso amministrativo al guest per il provisioning dell'agente e compatibilità con OpenSSH. Una VM compromessa con privilegi elevati potrebbe alterare il report o l'agente: la validazione garantisce coerenza e controlli d'identità, non un'attestazione hardware indipendente dell'integrità.
- **Monitoraggio periodico, non istantaneo.** Una modifica tra due controlli può essere rilevata in ritardo o non essere osservata se scompare prima del controllo successivo.
- **Quattro policy SSH.** Non vengono analizzati malware, vulnerabilità applicative, tentativi di intrusione o tutto il traffico di rete.
- **Guest non raggiungibile.** In caso di timeout o errore SSH non viene inventato un report NON_COMPLIANT. Dopo l'isolamento il Controller non ripete l'accesso SSH; per correggere la VM serve un canale amministrativo disponibile.
- **Ripristino distinto dalla correzione.** Il rollback ripristina la rete, non ripara la configurazione interna. Il monitor non viene riavviato automaticamente da RESTORE.
- **Notifiche best effort.** La consegna e-mail dipende dalla configurazione, dalla connettività e dal servizio esterno. Il successo della quarantena non dipende dall'e-mail.
- **Persistenza locale.** I file JSON sono adeguati al laboratorio, ma una gestione distribuita o multi-tenant richiederebbe una strategia di persistenza, coordinamento e autorizzazione differente.
- **Identificazione dello stato di quarantena.** La vista Horizon usa l'associazione esclusiva del gruppo alle porte come criterio; non costituisce una verifica di ogni flusso di rete né un sostituto della validazione del gruppo e della port security.
- **Configurazione e stato del demone.** `sshd -T` legge la configurazione risultante dai file; eventuali modifiche non ricaricate possono risultare non conformi anche se il demone in esecuzione conserva i valori precedenti. La demo usa intenzionalmente questa distinzione.
- **Portabilità non universale.** L'installazione automatizzata dell'host e il provisioning del target sono separati. La compatibilità con ogni release, backend di rete o topologia OpenStack non è stata dimostrata.

---

## 8. Struttura della repo e test

### Codice applicativo

| File | Cosa fa |
|---|---|
| [`src/compliance_agent.py`](src/compliance_agent.py) | Legge la configurazione SSH, recupera i metadata e genera il report. |
| [`src/policy_engine.py`](src/policy_engine.py) | Carica le policy YAML e confronta valori effettivi e attesi. |
| [`src/compliance_controller.py`](src/compliance_controller.py) | Recupera il report via SSH, lo valida, verifica la quarantena, decide le azioni e gestisce le notifiche. |
| [`src/config_loader.py`](src/config_loader.py) | Carica la configurazione dei Security Group. |
| [`src/target_config.py`](src/target_config.py) | Carica e valida la configurazione protetta della VM autorizzata. |
| [`src/openstack_client.py`](src/openstack_client.py) | Modulo di connessione ai servizi OpenStack. |
| [`src/quarantine.py`](src/quarantine.py) | Gestore Python dei Security Group, con status, quarantena, ripristino e DRY RUN. Il Controller usa questo script per la simulazione. |
| [`src/horizon_report.py`](src/horizon_report.py) | Pubblica atomicamente l'ultimo report destinato a Horizon. |
| [`src/logger.py`](src/logger.py) | Configura la registrazione degli eventi con rotazione dei log. |
| [`src/notifier.py`](src/notifier.py) | Invia notifiche e-mail mediante Apprise. |
| [`src/notification_state.py`](src/notification_state.py) | Salva e recupera lo stato delle notifiche e ordina gli identificativi delle violazioni. |

### Integrazione Horizon

| File | Cosa fa |
|---|---|
| `integrations/horizon/_2500_project_vm_quarantine_panel.py` | Registra il pannello nel dashboard Project, gruppo Compute. |
| `integrations/horizon/vm_quarantine/panel.py` | Definisce il pannello Horizon. |
| `integrations/horizon/vm_quarantine/urls.py` | Collega URL e funzioni Django. |
| `integrations/horizon/vm_quarantine/views.py` | Autorizza le richieste, comunica tramite socket, legge i report e interroga Neutron. |
| `integrations/horizon/vm_quarantine/templates/vm_quarantine/index.html` | Interfaccia del pannello. |
| `integrations/horizon/email_sender.py` | Componente di integrazione delle notifiche presente nel repository. |
| `integrations/horizon/notification_server.py` | Componente di integrazione delle notifiche presente nel repository; non va confuso con il socket di controllo. |

### Deployment e servizi

| File | Cosa fa |
|---|---|
| `devstack/settings` | Definisce servizio e variabili del plugin. |
| `devstack/plugin.sh` | Integra installazione, configurazione, avvio e pulizia con DevStack. |
| `deployment/guest/generate_cloud_init.py` | Genera il provisioning del guest Debian con chiavi separate e configurazione SSH. |
| `deployment/guest/run_agent.sh` | Wrapper previsto per l'esecuzione protetta dell'agente nel guest. |
| `deployment/host/install_directories.sh` | Predispone le directory runtime. |
| `deployment/host/install_horizon.sh` | Installa i collegamenti del pannello Horizon. |
| `deployment/host/install_manager.sh` | Installa il gestore privilegiato sull'host. |
| `deployment/host/install_user_units.sh` | Configura le unità systemd utente. |
| `deployment/host/generate_target.py` | Individua le risorse OpenStack e genera la configurazione target. |
| `deployment/host/generate_credentials.py` | Genera l'ambiente di autenticazione da credenziali applicative Keystone. |
| `deployment/host/generate_sudoers.py` | Genera le autorizzazioni sudoers dedicate. |
| `deployment/host/configure_target.sh` | Valida e installa la configurazione target, le credenziali e il sudoers. |
| `deployment/host/quarantine_manager.py` | Implementa le operazioni privilegiate per la VM e la porta autorizzate. |
| `deployment/host/run_manager.sh` | Wrapper del gestore privilegiato, installato in `/opt/vm-quarantine`. |
| `deployment/host/systemd/vm-quarantine-agent.service` | Servizio SSH Agent. |
| `deployment/host/systemd/vm-quarantine-control.service` | Servizio locale di controllo. |
| `deployment/host/systemd/vm-quarantine-monitor.service` | Servizio di monitoraggio periodico. |
| `scripts/monitor_control.py` | Server Unix Socket e gestione delle richieste a systemd e al gestore protetto. |
| `scripts/monitor_loop.sh` | Ciclo di monitoraggio con pausa di 60 secondi. |
| `scripts/setup_demo.sh` | Crea risorse e VM dimostrative tramite OpenStack e cloud-init. |
| `scripts/demo.sh` | Menu interattivo per il ciclo dimostrativo. |
| `scripts/emergency_restore.py` | Strumento separato di ripristino di emergenza; da usare soltanto con procedura amministrativa verificata. |
| `config/ssh-policies.yaml` | Politiche di conformità SSH. |
| `config/security-groups.yaml` | Politica di isolamento di rete. |
| `requirements.txt` | Dipendenze Python. |

### Test automatici

La suite usa `unittest`, fixture JSON e mock dei componenti esterni. Dalla directory principale del progetto, dopo aver installato le dipendenze:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

| File | Test individuati nel sorgente | Cosa verifica |
|---|---:|---|
| `tests/test_compliance.py` | 6 | Report valido, UUID errato, timestamp scaduto, policy mancante, stato incoerente e report conforme. |
| `tests/test_controller.py` | 2 | Assenza di quarantena per VM conforme e comportamento DRY RUN in caso di non conformità. |
| `tests/test_quarantine_manager.py` | 4 | Quarantena, ripristino, VM errata e Security Group non sicuro. |
| **Totale** | **12** | Test individuati nei tre moduli della versione consultata. |

`tests/fixtures/non_compliant_report.json` contiene un esempio di report utilizzato dai test. Il conteggio deriva dai metodi `test_*` presenti nel codice, non da una nuova esecuzione della suite. I test unitari non sostituiscono il collaudo end-to-end con DevStack, Debian, Horizon, SSH e Neutron reali.

### Stato del progetto

Il nucleo del progetto è stato collaudato in ambiente DevStack, includendo il rilevamento della violazione SSH, la quarantena reale, la notifica e il ripristino da Horizon. La versione documentata comprende anche il deployment automatizzato lato host, il provisioning cloud-init della VM e la configurazione del target protetto. La procedura completa di installazione della revisione corrente deve essere verificata sull'ambiente destinatario prima di considerarla pronta per l'uso operativo.

Repository: [gcennamo8-crypto/VM-Quarantine](https://github.com/gcennamo8-crypto/VM-Quarantine)
