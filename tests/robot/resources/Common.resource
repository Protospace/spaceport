*** Settings ***
Library    Browser
Library    String
Resource   Variables.resource

*** Keywords ***
Open Spaceport Browser
    New Browser    browser=${BROWSER}    headless=${HEADLESS}
    New Context
    New Page    ${BASE_URL}
    Set Browser Timeout    ${DEFAULT_TIMEOUT}

Register Test Member And Log In
    Open Spaceport Browser
    Go To Home Page

    ${suffix}=    Generate Random String    8    [LOWER]
    ${username}=    Set Variable    portal${suffix}.journey${suffix}
    ${password_random}=    Generate Random String    24    [LETTERS][NUMBERS]
    ${password}=    Set Variable    ${password_random}a!
    Set Suite Variable    ${REGISTERED_USERNAME}    ${username}
    Set Suite Variable    ${REGISTERED_PASSWORD}    ${password}

    Wait For Elements State    input[name="first_name"]    visible
    Fill Text Safely    input[name="first_name"]    Portal
    Fill Text Safely    input[name="last_name"]    Journey${suffix}
    Fill Text Safely    input[name="preferred_name"]    Portal${suffix}
    Fill Text Safely    input[name="email"]    portal-${suffix}@example.invalid
    Click When Ready    text=I am new to Protospace
    Fill Text Safely    input[name="password1"]    ${REGISTERED_PASSWORD}
    Fill Text Safely    input[name="password2"]    ${REGISTERED_PASSWORD}
    Click When Ready    text=I am ready to pay
    Click When Ready    text=I am okay with sharing a photo
    Click When Ready    form:has(input[name="first_name"]) button:text-is("Sign Up")

    Wait For Elements State    input[name="phone"]    visible
    Fill Text Safely    input[name="phone"]    403-555-0100
    Click When Ready    css=.ui.dropdown.search
    Fill Text Safely    css=.ui.dropdown.search input.search    a
    ${has_helper}=    Run Keyword And Return Status    Wait For Elements State    css=.ui.dropdown .menu.visible .item:first-child    visible    3s
    IF    ${has_helper}
        Click When Ready    css=.ui.dropdown .menu.visible .item:first-child
    END
    Click When Ready    form:has(input[name="phone"]) button:text-is("Submit")
    Wait For Elements State    text=Latest Training    visible
    Wait For Elements State    text=Latest Transactions    visible

    Click When Ready    css=.right.menu .item:has(i.sign.out.icon)
    Click When Ready    css=.right.menu .item:has(i.sign.out.icon)
    Wait For Elements State    text=Log In to Spaceport    visible
    Fill Text Safely    input[name="username"]    ${REGISTERED_USERNAME}
    Fill Text Safely    input[name="password"]    ${REGISTERED_PASSWORD}
    Click When Ready    button:text-is("Log In")
    Wait For Elements State    text=Latest Training    visible
    Wait For Elements State    text=Latest Transactions    visible

Close Spaceport Browser
    Run Keyword And Ignore Error    Close Browser

Go To Home Page
    Go To    ${BASE_URL}
    Wait Until Spaceport Page Ready

Wait Until Spaceport Page Ready
    Wait For Load State    domcontentloaded
    Wait For Elements State    [data-testid="home-stats-section"]    visible

Wait For Url Contains
    [Arguments]    ${partial}
    ${url}=    Get Url
    Should Contain    ${url}    ${partial}

Click When Ready
    [Arguments]    ${selector}
    Wait For Elements State    ${selector}    visible
    Wait For Elements State    ${selector}    enabled
    Click    ${selector}

Fill Text Safely
    [Arguments]    ${selector}    ${value}
    Wait For Elements State    ${selector}    visible
    Fill Text    ${selector}    ${value}

Page Should Contain Text
    [Arguments]    ${text}
    Wait For Elements State    text=${text}    visible

Page Header Should Be
    [Arguments]    ${heading}
    ${actual}=    Get Text    css=div.ui.large.header
    Should Be Equal As Strings    ${actual}    ${heading}

Capture Debug Artifact
    [Arguments]    ${name}=debug
    ${safe_name}=    Replace String Using Regexp    ${name}    [^A-Za-z0-9._-]    _
    Take Screenshot    path=results/${safe_name}.png
