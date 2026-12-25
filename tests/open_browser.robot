*** Settings ***
Documentation     Arguments of Open Browser, New Browser, New Context and New Page reach the right keyword.
...               Needs a real browser: robot -v CHANNEL:msedge tests/open_browser.robot
Library           Browser
Library           NetworkLog
Test Teardown     Close Browser    ALL


*** Variables ***
${CHANNEL}     ${None}
${HEADLESS}    ${True}
${URL}         data:text/html,<title>ok</title>


*** Test Cases ***
Same Positional Arguments As Open Browser
    Open Browser With Network Log    ${URL}    chromium    ${HEADLESS}    ${False}    ${True}    channel=${CHANNEL}
    Get Title    ==    ok

Url Is Optional
    Open Browser With Network Log    headless=${HEADLESS}    channel=${CHANNEL}
    Get Url    ==    about:blank

Url With Equals Sign
    Open Browser With Network Log    data:text/html,<title>a=b</title>    headless=${HEADLESS}    channel=${CHANNEL}
    Get Title    ==    a=b

New Browser Arguments
    Open Browser With Network Log    ${URL}    headless=${HEADLESS}    channel=${CHANNEL}
    ...    args=['--user-agent=from-args']    slowMo=10ms    timeout=20s    devtools=False
    ${agent}=    Evaluate JavaScript    ${None}    () => navigator.userAgent
    Should Be Equal    ${agent}    from-args

New Context And New Page Arguments
    Open Browser With Network Log    ${URL}    headless=${HEADLESS}    channel=${CHANNEL}
    ...    viewport={'width': 900, 'height': 500}    locale=th-TH    wait_until=domcontentloaded
    ${page}=    Evaluate JavaScript    ${None}    () => innerWidth + ' ' + navigator.language
    Should Be Equal    ${page}    900 th-TH

Viewport None As Text And As Variable
    FOR    ${size}    IN    None    ${None}
        Open Browser With Network Log    ${URL}    headless=${HEADLESS}    channel=${CHANNEL}
        ...    args=['--window-size=1000,700']    viewport=${size}
        ${width}=    Evaluate JavaScript    ${None}    () => outerWidth
        Should Be Equal As Integers    ${width}    1000
    END

Record Har Is Refused
    Run Keyword And Expect Error    *recordHar cannot be used here*
    ...    Open Browser With Network Log    ${URL}    recordHar={'path': 'x.har'}

Unknown Argument Is Refused
    Run Keyword And Expect Error    *unexpected named argument 'viewprot'*
    ...    Open Browser With Network Log    ${URL}    headless=${HEADLESS}    channel=${CHANNEL}    viewprot=None
