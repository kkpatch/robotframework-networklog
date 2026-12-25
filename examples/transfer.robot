*** Settings ***
Documentation     Example: only Open Browser changes, to Open Browser With Network Log
Library           Browser
Library           NetworkLog
Suite Setup       Run Keywords
...               Open Browser With Network Log    ${BASE_URL}    headless=${HEADLESS}    slow_after=1s    channel=${CHANNEL}
...    AND        Login With Valid User    qa_user01    ${LOGIN_PASSWORD}
Test Setup        Go To    ${BASE_URL}/transfer
Suite Teardown    Close Browser


*** Variables ***
${BASE_URL}          http://127.0.0.1:8099
${HEADLESS}          ${False}
${CHANNEL}           ${None}
# For the mock site only. Never keep a real password in a test file.
${LOGIN_PASSWORD}    demo


*** Test Cases ***
TC001 Transfer succeeds
    Transfer To Account    1234568820    100
    Wait For Elements State    id=transfer-success    visible    timeout=3s

TC002 API returns an error
    [Documentation]    Fails on purpose, to show the network table in log.html
    Transfer To Account    1234568820    999
    Wait For Elements State    id=transfer-success    visible    timeout=3s

TC003 APIs succeed but the screen is wrong
    [Documentation]    Fails on purpose, although every API returns 200
    Transfer To Account    1234568820    100
    Get Text    id=result    ==    Transfer complete: 100

TC004 API is slow
    [Documentation]    Fails on purpose. The API returns 200 but takes longer than slow_after, set to 1 second.
    Transfer To Account    1234568820    555
    Wait For Elements State    id=transfer-success    visible    timeout=3s
    Get Text    id=result    ==    Transfer complete within 1 second


*** Keywords ***
Login With Valid User
    [Arguments]    ${username}    ${password}
    Fill Text      id=username    ${username}
    Fill Secret    id=password    $password
    Click          id=login
    Wait For Elements State    id=home    visible

Transfer To Account
    [Arguments]    ${account_no}    ${amount}
    Fill Text    id=account    ${account_no}
    Fill Text    id=amount     ${amount}
    Click        id=confirm
