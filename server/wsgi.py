from common.configuration import API_DISABLED_FUNCTIONS
from server.app import App

application = App(disabled=API_DISABLED_FUNCTIONS)
