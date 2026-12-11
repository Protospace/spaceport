*** Settings ***
Resource    ../resources/Common.resource
Suite Setup    Register Test Member And Log In
Suite Teardown    Close Spaceport Browser
Test Tags    journey    authenticated    member
Test Teardown    Run Keyword If Test Failed    Capture Debug Artifact    ${TEST NAME}

*** Test Cases ***
Member Dashboard Shows Membership Summaries
    Go To    ${BASE_URL}
    Page Should Contain Text    Latest Training
    Page Should Contain Text    Latest Transactions

Member Can Open Account Settings
    Go To    ${BASE_URL}/account
    Page Should Contain Text    Account Settings
    Page Should Contain Text    Member Details
    Page Should Contain Text    Change Password

Member Can Review Training And Machine Access
    Go To    ${BASE_URL}/training
    Page Should Contain Text    Your Machine Access
    Page Should Contain Text    Your Training

Member Can Review Access Cards
    Go To    ${BASE_URL}/cards
    Page Header Should Be    Cards / Access
    Page Should Contain Text    Your Cards
    Page Should Contain Text    API Key

Member Can Review Transactions
    Go To    ${BASE_URL}/transactions
    Page Should Contain Text    Your Transactions

Member Can Open Paymaster
    Go To    ${BASE_URL}/paymaster
    Page Header Should Be    Paymaster
    Page Should Contain Text    Member Dues

Member Can Review Storage Locations
    Go To    ${BASE_URL}/storage
    Page Should Contain Text    Storage Locations

Member Can Browse The Member Directory
    Go To    ${BASE_URL}/members
    Page Header Should Be    Member List

Member Can Search And Filter Courses
    Go To    ${BASE_URL}/courses
    Page Header Should Be    Courses
    Fill Text Safely    input[aria-label="search products"]    robot-test-no-results
    Click When Ready    text=Clear
    Click When Ready    text=No Filter

Member Can Browse And Sort Classes
    Go To    ${BASE_URL}/classes
    Page Header Should Be    Class List
    Click When Ready    text=Sort by date
    Fill Text Safely    input[aria-label="search products"]    robot-test-no-results
    Click When Ready    text=Clear
    Click When Ready    text=No Filter

Member Cannot Open Director Administration
    Go To    ${BASE_URL}/admin
    Page Should Contain Text    The page you requested can't be found!
